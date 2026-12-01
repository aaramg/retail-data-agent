import os

import google.auth
import pytest
from dotenv import load_dotenv
from google.auth.exceptions import DefaultCredentialsError
from google.cloud import bigquery


@pytest.fixture(scope="session")
def bigquery_client() -> bigquery.Client:
    load_dotenv()
    project = os.getenv("GOOGLE_CLOUD_PROJECT")
    if not project:
        pytest.skip("GOOGLE_CLOUD_PROJECT is not set")
    try:
        google.auth.default()
    except DefaultCredentialsError:
        pytest.skip("no Application Default Credentials; run `gcloud auth application-default login`")
    return bigquery.Client(project=project)
