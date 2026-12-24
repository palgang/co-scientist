# Research: Per-run, per-agent model selection

## R1. One shared check

- **Decision**: `model_choice.check(config, models, allowed)` returns one problem per offending agent, each with the agent, a message and whether it is a capability problem. The API turns problems into a 422, the CLI into exit code 1 or 5.
- **Rationale**: FR-005 and SC-004 need identical answers. Capability problems come from `plan_agents`, which `run plan` and the worker already use, so there is no second rule set.
- **Alternatives**: reusing `apply_overrides` with string arguments (it stops at the first problem and knows no allow-list).

## R2. Which profiles are Gemini

- **Decision**: chat profiles with `provider = "gemini"`, or Vertex `openai_compatible` profiles whose model ID is `google/gemini-…`.
- **Rationale**: covers both routes in `docs/models.md`. Other Google models (Gemma) are not Gemini.
- **Alternatives**: a new `family` key in profiles (configuration work for no gain).

## R3. Where the allow-list lives

- **Decision**: `TeamSettings.allowed_models`, a list of profile names, empty by default. What members see is the list intersected with the eligible profiles, computed on each request.
- **Rationale**: the issue asks for an admin setting. Intersecting means a profile removed from the configuration disappears by itself.
- **Consequence**: `GET /api/settings` leaves the key out for non-administrators (FR-009). `PUT /api/settings` without the key keeps the stored list, so an older client cannot clear it.
- **CLI**: reads the same list through `CO_SCIENTIST_HOSTED_STORE`. Without that variable there is no deployment and no allow-list.

## R4. What a run records

- **Decision**: `RunMeta.models = {chosen, default_model, defaults}`. `defaults` maps each assignable agent to its default profile when the run was submitted.
- **Rationale**: a deployment can set defaults per agent, so one name is not enough to keep them. The safety agent is left out: it always follows the deployment.
- **Unplanned runs**: a run can wait between submission and planning. The worker plans it with the recorded names; if one no longer exists the segment fails with a message naming it, rather than switching models silently.

## R5. Keeping the models after a restart

- **Finding**: the worker builds its providers from the deployment's *current* profiles, although the run holds a snapshot. Redefining a profile between segments would change the model while records kept the old name.
- **Decision**: for a planned run the worker builds providers from the run's own profiles, as `run start` already does, with the deployment's current region policy.

## R6. `--default-model` and safety

- **Finding**: without an `[agents.safety]` table, `--default-model` changes the safety model too.
- **Decision**: `apply_overrides` first pins the safety agent to its configured model and settings.
- **With an allow-list**: the option counts as a choice for every assignable agent it changes.

## R7. Nothing sensitive in the browser

- **Finding**: the hosted JSON export includes `run.config.profiles` with `project_id`, `base_url` and `api_key_env`; Vertex error messages quoted in status messages name the project.
- **Decision**: the hosted export drops those keys. Status messages are filtered when the API answers: `projects/<id>`, `project <number>` and URLs are replaced. Refusals name profiles, never locations or hosts.
- **Alternatives**: filtering when the message is stored (administrators would lose the detail, which stays in the bucket and logs).
- **Unchanged**: the local CLI's export, which never passes through a browser.

## R8. Record version

- **Decision**: additive optional fields, `schema_version` stays 1.
- **Rationale**: old records load with defaults. Older code ignores the fields, so a rollback keeps working but drops choices and the allow-list when it rewrites a record; this is documented.

## R9. The Gemini catalogue

- **Decision**: a data file in the package lists the models. `model_choice` turns an entry into a profile using the project of a configured Vertex profile, and adds it to a run only when chosen.
- **Rationale**: models stay configuration, not code. No new network access or permission. Adding every entry to every run would raise the budget reserve (it uses the dearest profile) and make a region policy refuse runs because of models they do not use.
- **Alternatives**: asking Vertex for its model list (a new API call and permission, and it does not say which models the project may call or where); a longer example configuration (every deployment would have to copy it).
- **Sources, 2026-12-24**: Google's model, lifecycle and location pages, read through search excerpts because the hosts were not reachable from the development environment; Google's Vertex pricing page, read directly; model IDs, limits and prices compared with LiteLLM 1.115.0's published model data.
- **Locations**: the documentation gives `global`, `us` and `eu` for the 3.6 to 3.8 Flash and Gemini 4 models, `global` only for 3.1 Pro Preview, and `global` and `us` for Helium. `eu` for 3.5 Flash, 3.5 Flash-Lite and 3.1 Flash-Lite comes from a third-party catalogue. 3 Flash Preview is `global`, as in `examples/config/vertex-eu.toml`.
- **Left out**: 2.0 and 2.5 models (retired by October 2026); Titanium (priced, but no published model ID); cyber, image, video, live, speech, embedding, robotics and computer-use models.
- **Prices**: 3.6 to 3.8 Flash use the price from January 2027, and 3.1 Pro Preview the rate for prompts over 200,000 tokens, so estimates err high.
- **Not verified**: a live call to each model. That needs credentials and spends money.
