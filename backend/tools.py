import os
import subprocess
import sys
from langchain_core.tools import tool
from dotenv import load_dotenv

load_dotenv()



@tool
def web_search(query: str) -> str:
    """Search the web for current information, facts, or research."""
    from tavily import TavilyClient
    client = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))
    response = client.search(query, max_results=5)
    results = response.get("results", [])
    if not results:
        return "No results found."
    return "\n\n".join(
        f"**{r['title']}**\n{r['url']}\n{r['content']}" for r in results
    )


@tool
def run_code(code: str) -> str:
    """Execute Python code and return stdout/stderr output."""
    try:
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=30,
        )
        output = result.stdout
        if result.stderr:
            output += f"\nSTDERR:\n{result.stderr}"
        return output.strip() or "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: code execution timed out after 30 seconds."
    except Exception as e:
        return f"Error: {e}"
