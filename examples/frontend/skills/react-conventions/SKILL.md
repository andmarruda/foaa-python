---
name: react-conventions
description: House rules for React components in this project
---
- Function components only, typed props with an exported `Props` interface.
- One component per file under `src/components/`, file name in PascalCase.
- Accessible by default: real `<button>` elements, `aria-label` when the text is not enough.
- No inline styles; plain class names are fine for a demo.
- Keep state local with `useState`; no global state for a single component.
