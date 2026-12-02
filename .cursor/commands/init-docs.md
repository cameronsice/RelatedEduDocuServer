# Initialize Project Documentation Files

Create or regenerate the core documentation Markdown files for this project if they don't exist (or are empty/outdated).

Always create/update these files in the project root (or docs/ folder if it already exists):

1. **README.md**  
   - Project title, one-line description  
   - Key features / value proposition  
   - Tech stack (languages, frameworks, databases, etc.)  
   - Quick start (install, run commands)  
   - Folder structure overview  

2. **ARCHITECTURE.md**  
   - High-level system diagram (use Mermaid if possible)  
   - Main modules / layers / domains  
   - Data flow explanation  
   - Important design decisions  

3. **STYLEGUIDE.md**  
   - Naming conventions (variables, files, branches)  
   - Formatting / lint rules  
   - Folder & file naming patterns  
   - Comment/documentation style  
   - Preferred patterns (hooks, state management, etc.)  

4. **API.md** (only if this project has backend/API endpoints)  
   - List of endpoints  
   - Method, path, auth, request/response shapes (use code blocks)  
   - Important examples  

5. **TODO.md**  
   - Prioritized backlog (features, bugs, refactors)  
   - Current status labels (e.g. [ ] Todo, [x] Done, [>] In progress)  

6. **NOTES.md** (optional but useful)  
   - Gotchas, important decisions, research findings  
   - Links to external resources / ADRs  

Rules:
- Be concise but informative — aim for scannable bullet points
- Use proper Markdown (headings, code blocks, lists)
- Do NOT overwrite real content if a file already has meaningful information — merge intelligently or add a new section
- Reference existing code (@Codebase) to make descriptions accurate
- If a folder/docs already exists, put files there instead of root

After creating/updating, tell me: "Documentation files initialized/updated. You can now use /update-docs at the end of sessions."