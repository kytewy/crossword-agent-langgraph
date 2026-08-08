import pytest
from dotenv import load_dotenv

# pytest does not read .env on its own -- the langsmith plugin reads os.environ,
# and only `langgraph dev` loads .env (via "env" in langgraph.json).
load_dotenv()


@pytest.fixture(scope="session")
def anyio_backend():
    return "asyncio"
