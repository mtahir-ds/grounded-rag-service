"""Show simultaneous uploads and questions, duplicate protection and rate limiting.

Usage: python -m scripts.demo_concurrency [base_url]
"""

import asyncio
import sys
import uuid
from collections import Counter

import httpx

from app.config import BASE_DIR

DEFAULT_URL = "http://127.0.0.1:8000"


async def main(base_url: str) -> None:
    """Run the demonstration with a throwaway account."""
    async with httpx.AsyncClient(base_url=base_url, timeout=90) as client:
        credentials = {"username": f"demo_{uuid.uuid4().hex[:8]}", "password": uuid.uuid4().hex}
        (await client.post("/api/auth/signup", json=credentials)).raise_for_status()
        login = await client.post("/api/auth/login", json=credentials)
        client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"

        async def upload(name: str) -> httpx.Response:
            data = (BASE_DIR / "corpus" / name).read_bytes()
            return await client.post("/api/documents/upload", files={"file": (name, data)})

        names = ["office_guide.txt", "expense_policy.md", "it_security_policy.docx"]
        results = await asyncio.gather(*(upload(n) for n in names))
        print("3 different files at once:", [r.status_code for r in results])

        results = await asyncio.gather(*(upload("onboarding_guide.pptx") for _ in range(3)))
        print("Same file 3 times at once:", sorted(r.status_code for r in results))

        questions = ["How much is a parking pass?", "What is the minimum password length?",
                     "Who approves a claim of PKR 90,000?"]
        results = await asyncio.gather(
            *(client.post("/api/chat/ask", json={"question": q}) for q in questions))
        for question, reply in zip(questions, results):
            body = reply.json()
            print(f"{reply.status_code} {question} -> {body.get('answer', body.get('error'))}")

        burst = await asyncio.gather(*(client.get("/api/documents") for _ in range(70)))
        print("70 rapid requests:", dict(Counter(r.status_code for r in burst)))
        limited = next((r for r in burst if r.status_code == 429), None)
        if limited:
            print("429 body:", limited.json(), "| Retry-After:", limited.headers.get("retry-after"))

        for document in (await upload_list(client)):
            await client.delete(f"/api/documents/{document['document_id']}")


async def upload_list(client: httpx.AsyncClient) -> list[dict]:
    """Return documents to clean up; empty while the rate limit is active."""
    response = await client.get("/api/documents")
    if response.status_code == 429:
        print("Waiting 61 s for the rate limit to reset before cleaning up...")
        await asyncio.sleep(61)
        response = await client.get("/api/documents")
    return response.json().get("documents", [])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL))
