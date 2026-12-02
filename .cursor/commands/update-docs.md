# Update Project Documentation Files

At the end of a coding session, quickly scan recent changes and keep the documentation files up-to-date.

Target files (only update the ones that need changes):

- README.md → update features, quick start, tech stack if changed
- ARCHITECTURE.md → reflect new modules, changed data flows, new decisions
- STYLEGUIDE.md → add new conventions/patterns that appeared in code
- API.md → add/modify endpoints, request/response examples
- TODO.md → move completed items, add new tasks, update priorities
- NOTES.md → capture new gotchas, decisions, alternatives considered
- CHANGELOG.md → log very breifly the changes made to in the shortest possible style with todays date.

Rules:
- Only add/update — never delete meaningful content
- Be very concise — prefer bullets over long paragraphs
- Use @Codebase to understand what actually changed recently
- If nothing meaningful changed in a file, write: "No updates needed for [filename]"
- Prefer diff-style language: "Added X", "Changed Y to Z", "New endpoint POST /..."
- After finishing, summarize: "Updated docs for: [list changed files]. Ready for commit."

Commit suggestion:
Stage these files and commit with message like:  
"chore(docs): update project documentation after session"

Start now — scan codebase and update only what's necessary.