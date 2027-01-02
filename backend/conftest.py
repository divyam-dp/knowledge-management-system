"""Keep the entire backend pytest run isolated from developer dotenv files."""

import os


# Load before any application modules in tests/ or evaluation/tests/ import
# Settings. Empty disables dotenv; synthetic values satisfy the required fields
# without exposing or using developer credentials.
os.environ["KMS_ENV_FILE"] = ""
os.environ["MONGODB_URI"] = "mongodb://localhost:27017/kms-test"
os.environ["JWT_SECRET_KEY"] = "pytest-only-secret-that-is-not-used-1234"
os.environ["GROQ_API_KEY"] = "pytest-only-groq-placeholder"
