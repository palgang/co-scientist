# Contract: UI changes

Extends [004 contracts/ui.md](../../004-web-ui/contracts/ui.md).

| View | Hash | Extra API calls | Adds |
|---|---|---|---|
| New run | `#/new` | `GET /api/models` | "Models" section: one labelled selector per assignable agent, first option "Deployment default (…)", then the allowed models; a note that the safety screen is fixed. With no allowed models, a sentence instead of selectors |
| Run | `#/runs/{id}` | none | under "Goal, budget and models", the model of each agent, marked "chosen" or "default"; "not recorded" for older runs |
| Allowed models | `#/admin/models` | `GET`, `PUT /api/admin/models` | a checkbox per eligible Gemini profile and catalogue model with label, capabilities, notes and price known or unknown; "Tick all"; the models the region policy refuses; Save |
| Runs | `#/` | none | link "Allowed models", administrators only |

- A refused submission keeps every selection and shows the API's message above the form.
- Opening the admin screen without the role shows the API's refusal.
- The screen has no field to create or edit a profile, an endpoint or a key.
