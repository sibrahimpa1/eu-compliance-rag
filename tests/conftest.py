import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("RETRIEVAL_MODE", "bm25")      # tests never download a model
os.environ.setdefault("LEXRAG_WORKER", "0")          # tests run jobs themselves
os.environ.setdefault("LLM_PROVIDER", "extractive")  # tests never call an API
