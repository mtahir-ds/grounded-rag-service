# AI usage disclosure

## Tools and models used for development

| Tool | Model | Used for |
|---|---|---|
| Claude Code (VS Code extension) | Claude Sonnet 5.5 (`claude-sonnet-5-5`) | Code, tests, notebook, evaluation script, test corpus, golden questions, documentation drafts, git command suggestions, Vercel CLI setup |

Git commits, pushes and merges were run manually by me.

<!-- TODO before submission: add any other AI tool you used (for example for the design plan),
     or delete this comment. -->

## Models used inside the application

| Purpose | Model |
|---|---|
| Embeddings | `gemini-embedding-2` (1,536 dimensions) |
| Answers | `gemini-3.5-flash-lite`, then `gemini-3.1-flash-lite`, then Groq `openai/gpt-oss-20b` |
| OCR | Gemini vision |
| Prompt-injection classifier | Groq `meta-llama/llama-prompt-guard-2-86m` |
| Evaluation judge | Groq `openai/gpt-oss-120b` |

## Configuration

- Claude Code: default settings; a project memory note instructed it never to commit or push.
- Claude Code additions during the project: web page fetch and web search (pricing and Vercel setup),
  Vercel CLI, Vercel agent plugin and Vercel MCP server entry.
- Application settings: [app/config.py](../app/config.py).

## Prompts

Attached to the first prompt: the project brief, the grading rubric and my design plan.

1. "This the project we have to build now the time is 1:38 pm and deadline is 11:59 PM to submit it, I want the project to be complete and deployed, I don't have money so we will use free options. I am attaching the plan that I designed and told already to the teacher, I want you to understand this project and give me suitable name of github repository for this project. I have attached the design plan, Use less tokens in optimize way, make this project professional, you will not commit anything on github, you will just tell me when should we commit, you will give me commands of git I will do it manually and you don't add co authored by claude in the github commands. you can ask questions about this"
2. "Questions: 1. Answer: I am not sure. 2. Answer: I don't have my documents 3. Answer: yes include bonuses 4. Answer: Ignore we will use from scratch. I got groq console key free and qdrant cloud api key and url I got that, and I will deploy on vercel. and render.com was not loading in my browser."
3. "check did you add unecessary files in gitignore because i see 6k+ unstaged changes, and I have added api keys in .env. And here's the output, I didn't ran git commands. and here is the remote repo url: https://github.com/mtahir-ds/grounded-rag-service.git."
4. "pushed"
5. "done:" followed by the pasted terminal output of the git commands.
6. "continue"
7. "done, I ran github commands and I took screenshots and saved them in the folder you told me"
8. "Set up Vercel for me. Fetch https://vercel.com/get-started.md and follow it."
9. "I have deployed it https://grounded-rag-service.vercel.app/"
10. "done:" followed by the pasted terminal output of my evaluation run.
11. With two screenshots: "I want you to check our UI, we need to make it more professional and modern. reference online templates if unsure and make it polished and nice like in a real production"
12. With a screenshot: "build frontend like modern tools chatgpt like them, and show the citations and retrieved chunks in right side of the window(mentioned in the portfolio 1 guidlines) and chat interface in mid position (center) and in left side bar show other stuff, I don't know wether we should include history of chat. and in dashboard(monitoring) there should go total cost I guess."
13. "what I have to record tell me"
14. "what I have to submit from in google classroom?"

## Chat history

[chat-history/claude-code-chat.md](chat-history/claude-code-chat.md): the Claude Code conversation
for this project, with tool outputs omitted and keys, email addresses and account names redacted.
