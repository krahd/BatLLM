> ![BatLLM logo](./images/logo-small.png) **[Project](../README.md) · [Documentation](README.md) · [User Guide](USER_GUIDE.md) · [FAQ](FAQ.md) · [Contributing](CONTRIBUTING.md) · [Status](../STATUS.md) · [Releases](https://github.com/krahd/BatLLM/releases)**

# User Guide

BatLLM is a two-player battle game mediated by language models. Each human player writes a prompt for a bot. The model reads that prompt and returns one command at a time; BatLLM executes the command in the arena.

Players do not control the bots directly during ordinary play. The point is to learn how strategy, wording, model choice, prompt augmentation, and conversation history affect what the model actually does.

![BatLLM gameplay demonstration](./screenshots/quick_demo.gif)

## Before playing

Install and launch BatLLM using the instructions in the [project README](../README.md).

For play with the default Ollama provider you also need:

- a local Ollama installation;
- at least one model installed in Ollama; and
- enough memory for the model you choose.

BatLLM can open the official Ollama download page and can manage the configured local service from **Settings → Ollama Config**.

In **Settings → Ollama Config**, **Small model options**
offers a short list of exact, dated catalogue tags. The standalone configurator
has the same list under **Small models**. These are download-size estimates,
not RAM requirements, a quality ranking or verified availability. Local host
memory is shown separately from the configured serving host; model-store space
is unknown until its actual path can be established. You can still use the
ordinary catalogue or enter any model name manually. Selecting a tag does not
download it or change the gameplay model; the existing download confirmation
and **Use Selected** action remain separate.

> [!CAUTION]
> The Ollama controls affect the real local installation. Starting or stopping the service, downloading a model, deleting a model, or changing the selected model can affect other Ollama-based tools on the same machine.

## Playing through OpenAI

1. Open **Settings → Gameplay provider** and choose **OpenAI**. Enter an exact Responses-compatible model ID available to your OpenAI project, such as `gpt-4o-mini-2024-07-18`, and paste the key into the masked **OpenAI API key** field.
2. Use **Test connection** to check model access. This sends an authenticated model lookup to OpenAI. It sends no player prompt and grants no gameplay consent.
3. Choose **Set Temporarily** for this run or **Set as Defaults** to remember the provider and model. The key stays in memory. On macOS, **Save to Keychain** writes or replaces the “BatLLM OpenAI” password. **Load from Keychain** retrieves it on a later run. You can remove the item in Keychain Access. BatLLM excludes credentials from configuration and saved games.
4. Submit both players’ prompts as usual. For each bot action, **Send one move** authorises one request to the displayed model. The request includes that bot’s prompt, system instructions, the active conversation history and any augmented game state. OpenAI may retain the input and charge for input and output. BatLLM requests at most 256 output tokens with storage disabled. A timeout can still incur a charge.
5. **Cancel round** declines the request and restores the board and conversation to the start of the round. An approved request that fails records an error for that move. BatLLM makes a single attempt.

![OpenAI selected in Game Settings, with the masked API key and connection and Keychain controls](screenshots/openai-settings.png)

If a request fails, the player’s command history shows `ERR` and a sanitised diagnostic. For example, `rate_limit_exceeded` means to wait before sending another move. `insufficient_quota` means to check credits and spending limits. A project or API key spending-limit code identifies which limit to review. If OpenAI supplies only HTTP 429, BatLLM leaves the cause unspecified. A model identity mismatch means the returned ID differed from the requested ID. Enter the dated ID in Settings. [OpenAI error codes](https://developers.openai.com/api/docs/guides/error-codes)

The provider is selected at round start. Switching between Ollama and OpenAI starts a fresh conversation for the new provider.

## Your first game

1. Launch BatLLM.
2. Open **Settings**.
3. Open **Ollama Config**.
4. Start Ollama if it is stopped.
5. Select an installed model with **Local Models**, then press **Use Selected**.
6. Return to the home screen.
7. Each player writes a prompt and presses **Submit**.
8. The round starts after both prompts have been submitted.
9. Watch the actions, then open **History** to inspect the model inputs and outputs.
10. Write revised prompts for the next round.

A useful learning rhythm is: **prompt → observe → inspect → revise**.

## Sessions, games, rounds, and turns

BatLLM uses four nested levels:

- A **session** is one execution of the application.
- A session can contain one or more **games**.
- A game contains one or more **rounds**.
- A round contains a sequence of **turns**.

At the start of each round, both players submit the prompt that will guide their bot throughout that round. During each turn, both bots may execute one command, unless a bot is destroyed before the second action occurs.

The configured round and turn limits are shown and edited in **Settings**.

## Objective and core rules

The objective is to reduce the opposing bot's health to zero while keeping your own bot alive.

- Bots can move, rotate, raise or lower their shields, and fire.
- A bot cannot fire while its shield is raised.
- A shot that reaches the opponent may be blocked by the shield or remove health.
- The game ends immediately when a bot's health reaches zero.
- A round also ends when its configured turn limit is reached.
- If the game has more rounds remaining and both bots are alive, the players can submit new prompts for the next round.

The first bot to act is chosen at the start of a round. That order remains fixed for the round.

## Command language

The model should return exactly one recognised command. Extra prose or malformed output is treated as an invalid action.

| Command | Meaning | Example |
| --- | --- | --- |
| `C<angle>` | rotate clockwise | `C90` |
| `A<angle>` | rotate anticlockwise | `A45` |
| `M` | move forward using the configured default step | `M` |
| `M<distance>` | move forward by a supplied normalised distance | `M0.2` |
| `S1` | raise the shield | `S1` |
| `S0` | lower the shield | `S0` |
| `S` | toggle the shield | `S` |
| `B` | fire, provided the shield is down | `B` |

Angles and distances must be finite numbers with no surrounding text. Commands are case-insensitive after BatLLM strips leading and trailing whitespace, but prompts should still ask for the exact uppercase form to reduce ambiguity.

## Prompting modes

### Prompt augmentation

When **Prompt Augmentation** is enabled, BatLLM prepends structured game-state information to the player's prompt. This gives the model direct information about positions, rotations, health, and shields.

When it is disabled, the model receives the player's text without the structured game-state block.

Prompt augmentation changes the information available to the model. It does not guarantee a valid or strategically useful command.

### Independent and shared contexts

When **Independent Models** is enabled, each bot has a separate conversation history.

When it is disabled, both bots use one shared history. Shared context can expose one player's previous instructions or produce interference between strategies. This is an intentional experimental condition, not a private two-channel mode.

Each new game starts with a fresh model conversation history.

## Main screens

### Home

The home screen contains:

- one editable prompt area for each player;
- prompt-history controls;
- the arena and current bot state;
- **Settings**;
- **History**;
- **Game Analyzer**;
- **Save Session**; and
- the control for starting a new game.

Prompts cannot be replaced while a round is already running. A rejected submission remains in the editor so it can be submitted after the round ends.

Pressing `Esc` follows the configured exit behaviour. BatLLM may ask for confirmation, offer to save the session, or exit immediately depending on the settings.

### Settings

The settings screen controls:

- gameplay provider and OpenAI model;
- total rounds;
- turns per round;
- initial health;
- bullet damage;
- shield size;
- default movement step;
- independent or shared model contexts;
- prompt augmentation;
- exit confirmation;
- save-on-exit prompting;
- automatic Ollama startup; and
- automatic Ollama shutdown.

Use **Set Temporarily** to apply values for the current execution without saving them as defaults. These execution overrides are excluded from later model and timeout preference saves. Use **Set as Defaults** to write them to the active configuration file.

`Esc` behaves like **Cancel** and returns to the home screen.

### History

The History screen shows compact per-bot histories and the fuller session record. Use it to compare:

- the player's prompt;
- any augmented game state;
- the raw model response;
- the parsed command; and
- the resulting action.

The explicit **Back** button returns to the home screen.

### Game Analyzer

The Game Analyzer is a read-only mode for saved sessions. Open it from the home screen or launch it separately with:

```bash
python run_game_analyzer.py
```

The analyzer can:

- load one saved-session JSON file;
- select a game and round;
- step through turn starts and individual bot actions;
- reconstruct the board from the saved rules and ordered plays;
- show prompts, raw responses, parsed commands, state changes, model metadata, and replay warnings.

**Refresh** updates Recent Sessions and the current file-list directory. It keeps an existing selection and refreshes its preview; a deleted selection is cleared. Long previews and recent-file summaries can be scrolled. If the saved-session folder is unavailable, browse another folder or retry Refresh. Recent Sessions omits missing and non-regular entries; the analyser refuses to open directories and other non-regular files.

The user-facing analyzer supports the current BatLLM session schema v2. Older top-level list exports are rejected rather than replayed approximately.

## Saving sessions

**Save Session** writes an analyzer-compatible JSON file to the configured saved-session folder in the user data directory. See [state locations and legacy-session copying](STATE_AND_INSTALLATION.md).

Only completed turns are exported. An active turn or a cancelled zero-play turn is omitted so that unfinished state does not invalidate an otherwise useful session.

Saved rounds include a frozen gameplay-settings snapshot. The model metadata panel displays each round's recorded inference provider and model separately from the session metadata, which is captured when saving and may reflect a later selection. Older sessions without a recorded round route are not assigned an inferred model. Saving does not query the live server. The analyzer uses the rules recorded with the session rather than the current settings file.

Configuration and save locations depend on how BatLLM was launched. See [Installation channels and mutable state](STATE_AND_INSTALLATION.md).

## Ollama Config

The Ollama screen provides:

- installation or reinstallation launch;
- service start and stop controls (only a server started by BatLLM can be stopped);
- current service status;
- an output log;
- startup warm-up timeout controls;
- local model selection and deletion; and
- remote model discovery and download.

### Local models

A local model is already installed in Ollama. **Use Selected** saves the model choice only after readiness succeeds.

1. Open **Local Models**.
2. Choose a model.
3. Press **Use Selected**.

BatLLM saves the model name, attempts to warm it for gameplay, and records it as the last successfully served model when warm-up succeeds.

The status report treats an omitted model tag as `latest`; distinct explicit tags remain separate.

The local-model timeout controls can save or remove a per-model request-timeout override.

**Delete Selected** removes the model from the real local Ollama installation after confirmation.

Remote catalogue discovery lists Ollama model families and marks installed models. If discovery fails, use **Enter model name** in Ollama Config, enter a name from https://ollama.com/library, then press **Download Selected** and confirm. The standalone configuration editor also accepts an explicit model name before its confirmed **Pull** action. Starting Ollama never downloads a model; a missing configured model produces a recovery message. Selecting a model does not automatically unload other models used by local clients.

### Remote models

A model name identifies a downloadable model, whether or not automatic catalogue discovery is available.

1. Press **Enter model name** in the Remote Models section.
2. Enter a name from https://ollama.com/library.
3. Press **Download Selected** and confirm.

After a successful download, the model appears in the local model list and can be selected for play.

### Warm-up timeout

The warm-up timeout controls how long BatLLM waits when starting Ollama and preparing a model.

- **Save Warmup** stores the configured value.
- **Use Default** removes the override and returns to the built-in 30-second default.

This startup warm-up timeout is separate from per-request model timeouts.

## Troubleshooting

### The game starts but no actions occur

Check the History screen. The most common cause is a response that does not match the command language exactly.

### Ollama is installed but BatLLM cannot reach it

- confirm that Ollama is running;
- press **Refresh** in **Ollama Config**;
- verify the configured host and port; and
- inspect the Ollama output log.

### The model list is empty

Refresh the Ollama screen and confirm that the configured service is reachable. Remote catalogue access may also require network connectivity.

### A saved session will not open in the analyzer

The analyzer requires the current session-v2 envelope. Legacy top-level list exports are intentionally unsupported.

More detailed developer troubleshooting is in [CONTRIBUTING.md](CONTRIBUTING.md).
