"""uvicorn entry point: `uvicorn topple_pipeline.main:app`. Importing this module constructs the Store."""

from topple_pipeline.api import create_app
from topple_pipeline.config import get_settings

app = create_app(get_settings())
