"""uvicorn entry point: `uvicorn jenga_pipeline.main:app`. Importing this module constructs the Store."""

from jenga_pipeline.api import create_app
from jenga_pipeline.config import get_settings

app = create_app(get_settings())
