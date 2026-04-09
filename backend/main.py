"""
================================================================================
BellyBot v2 — FastAPI Backend (Filter-First Architecture)
================================================================================
"""

import json, os, numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity
from groq import Groq
from dotenv import load_dotenv

# ✅ Load environment variables FIRST
load_dotenv()

# ✅ Secure API key (NO HARDCODING)
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

if not GROQ_API_KEY:
    raise ValueError("❌ GROQ_API_KEY not found in environment variables")

app = FastAPI(
    title="BellyBot v2 API",
    description="Filter-First AI Recipe System: Hard Filter → SBERT → LLM",
    version="2.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ========================= CONFIG =========================

DIET_REQUIRED_TAGS = {
    "vegan": ["vegan"],
    "vegetarian": ["vegetarian", "vegan"],
    "pescatarian": ["pescatarian", "vegan", "vegetarian"],
    "jain": ["jain"],
    "keto": ["keto"],
    "halal": ["halal", "vegan", "vegetarian"],
    "paleo": ["omnivore"],
    "mediterranean": ["vegetarian", "pescatarian", "omnivore", "vegan"],
    "omnivore": ["omnivore", "vegetarian", "vegan", "pescatarian", "halal"],
}

DIET_EXCLUSION_RULES = {
    "vegan": ["meat","chicken","beef","pork","fish","egg","dairy","milk","cheese",
              "yogurt","ghee","cream","honey","gelatin","whey"],
    "vegetarian": ["chicken","beef","pork","fish","shrimp","tuna"],
    "pescatarian": ["chicken","beef","pork"],
    "jain": ["meat","chicken","onion","garlic","potato"],
    "halal": ["pork","bacon","alcohol"],
    "keto": [],
    "paleo": ["dairy","grain","sugar"],
    "mediterranean": [],
    "omnivore": [],
}

FITNESS_PREFERRED_TAGS = {
    "weight-loss": ["low-calorie","high-protein","fiber-rich"],
    "muscle-gain": ["high-protein","high-calorie"],
    "maintenance": [],
}

# ========================= LOAD MODEL =========================

print("\n🚀 BellyBot Starting...")

BASE_DIR = os.path.dirname(__file__)
MODEL_PATH = os.path.join(BASE_DIR, "saved_model")
DATASET_PATH = os.path.join(BASE_DIR, "..", "dataset", "recipes.json")
EMB_PATH = os.path.join(BASE_DIR, "recipe_embeddings.npy")

# SBERT
sbert = SentenceTransformer(
    MODEL_PATH if os.path.exists(MODEL_PATH)
    else "sentence-transformers/all-MiniLM-L6-v2"
)

# Dataset
with open(DATASET_PATH) as f:
    RECIPES = json.load(f)

# Embeddings
if os.path.exists(EMB_PATH):
    CORPUS_EMBEDDINGS = np.load(EMB_PATH)
else:
    CORPUS_EMBEDDINGS = sbert.encode(
        [r["search_text"] for r in RECIPES],
        show_progress_bar=True
    )
    np.save(EMB_PATH, CORPUS_EMBEDDINGS)

# Groq client
groq_client = Groq(api_key=GROQ_API_KEY)

# ========================= MODELS =========================

class HealthProfile(BaseModel):
    dietary_preference: Optional[str] = "omnivore"
    fitness_goal: Optional[str] = "maintenance"
    allergies: List[str] = []

class RecipeRequest(BaseModel):
    ingredients: str
    meal_type: str
    profile: HealthProfile

# ========================= CORE =========================

def hard_filter(recipes, profile):
    safe = []
    for r in recipes:
        text = " ".join(r.get("ingredients_raw", [])).lower()

        blocked = DIET_EXCLUSION_RULES.get(profile.dietary_preference, [])
        if any(word in text for word in blocked):
            continue

        if any(a.lower() in text for a in profile.allergies):
            continue

        safe.append(r)

    return safe

def rank(query, safe_recipes, goal):
    q_emb = sbert.encode([query])
    sims = cosine_similarity(q_emb, CORPUS_EMBEDDINGS[:len(safe_recipes)])[0]

    bonus = [
        sum(0.1 for t in FITNESS_PREFERRED_TAGS.get(goal, [])
            if t in r.get("health_tags", []))
        for r in safe_recipes
    ]

    final = sims + np.array(bonus)
    idx = np.argsort(final)[::-1][:3]

    return [safe_recipes[i] for i in idx]

# ========================= ROUTES =========================

@app.get("/")
def root():
    return {"status": "running", "recipes": len(RECIPES)}

@app.post("/generate")
def generate(req: RecipeRequest):

    safe = hard_filter(RECIPES, req.profile)

    if not safe:
        raise HTTPException(400, "No recipes match")

    query = f"{req.meal_type} {req.ingredients}"

    top = rank(query, safe, req.profile.fitness_goal)

    prompt = f"""
Generate 3 recipes using: {req.ingredients}
Return JSON only.
"""

    res = groq_client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[{"role": "user", "content": prompt}],
    )

    return {"result": res.choices[0].message.content}

# ========================= RUN =========================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
    