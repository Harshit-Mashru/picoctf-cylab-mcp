# PicoCTF Challenge Solving Rules

## When to Use This
ALWAYS load this when working on PicoCTF/CyLab Academy challenges.

## Workflow

1. **List challenges**: Use `picoctf_list_challenges` with filters (category, difficulty)
2. **Launch instance**: Use `picoctf_launch_instance` with the challenge ID
   - This returns the FULL challenge description, download links, and connection endpoints
   - Hints are HIDDEN by default — try to solve without hints first
   - WAIT for this response before doing anything else
   - DO NOT call `get_challenge` separately — the instance response has everything
3. **Read the description carefully**: Extract download URLs, connection info (nc host port), and endpoints
4. **Download files**: Use `curl` or `picoctf_download` for any files in the description
5. **Solve**: Use shell tools (python, curl, nc, etc.) to solve the challenge
6. **Submit flag**: Use `picoctf_submit_flag` with the challenge ID and flag string
7. **If stuck**: ONLY THEN use `show_hints=true` on `launch_instance`/`get_instance`, or `picoctf_get_hints` (requires active instance)

## Hints Policy
- Hints are only available from the INSTANCE endpoint, not from `get_challenge`
- Hints are STRIPPED from instance responses by default
- The response will say "[N hints available — use show_hints=true to reveal]"
- Follow this STRICT escalation sequence:
  1. **First**: Try to solve WITHOUT any hints (at least 2-3 genuine attempts)
  2. **If stuck**: Request hints with `show_hints=true` on `launch_instance` or `get_instance` — hints come as an ordered list
  3. **Read only hint #1** — ignore the rest. Try solving with just that hint (2-3 attempts)
  4. **Still stuck**: Read hint #2. Try again (2-3 attempts)
  5. **Continue** one hint at a time until solved or all hints exhausted
- Do NOT read all hints at once — treat them as sequential lifelines
- To get hints, either:
  - Call `picoctf_get_hints` with the challenge ID (requires an active instance)
  - Call `picoctf_launch_instance` or `picoctf_get_instance` with `show_hints=true`
- `picoctf_get_challenge` does NOT return hints — don't use it for hints
- Do NOT set `show_hints=true` on the first attempt

## Final Report (REQUIRED)
After every challenge attempt, report:
- **Hints used**: "Solved WITHOUT hints" or "Solved WITH N hint(s) (hint #1, #2, ...)"
- **Approach**: Brief summary of how you solved it
- **Attempts**: How many solve attempts before success
- This applies whether you solved it or gave up — always state hint usage

## Instance Management
- `launch_instance` does PUT + polls GET automatically — it returns when the instance is running
- The response includes: description, endpoints, status, expires_in (hints stripped)
- If it times out, call `picoctf_get_instance` after 30 seconds
- PUT on an already-running instance RESTARTS it
- **Instances expire** — the `expires_in` field shows seconds remaining
  - If `expires_in` is low (< 300 seconds / 5 minutes), restart the instance
  - If a connection fails mid-solve, FIRST call `picoctf_get_instance` to check status and expiry
  - If expired or stopped, call `launch_instance` again to restart

## Flag Submission
- Use `picoctf_submit_flag` tool with EXACT types:
  - `challenge_id`: STRING — the challenge slug/ID exactly as returned by list_challenges
  - `flag`: STRING — the exact flag including `picoCTF{...}` wrapper

## Argument Types (STRICT)

| Tool | Argument | Type | Example |
|------|----------|------|---------|
| `picoctf_list_challenges` | `category` | INTEGER | `5` |
| `picoctf_list_challenges` | `difficulty` | INTEGER | `1`=Easy `2`=Medium `3`=Hard |
| `picoctf_list_challenges` | `event` | INTEGER | `3` |
| `picoctf_list_challenges` | `search` | STRING | `"buffer overflow"` |
| `picoctf_list_challenges` | `hide_solved` | BOOLEAN | `true` |
| `picoctf_get_challenge` | `challenge_id` | STRING | `"challenge-slug"` |
| `picoctf_launch_instance` | `challenge_id` | STRING | `"challenge-slug"` |
| `picoctf_launch_instance` | `show_hints` | BOOLEAN | `false` (default) |
| `picoctf_submit_flag` | `challenge_id` | STRING | `"challenge-slug"` |
| `picoctf_submit_flag` | `flag` | STRING | `"picoCTF{...}"` |

## API Response Fields

### `list_challenges` response (`/api/challenges/`)
| Field | Type | Notes |
|-------|------|-------|
| `results` | array | Array of challenge objects (same fields as `get_challenge` below) |
| `count` | integer | Total number of matching challenges |

### `get_challenge` response (`/api/challenges/<id>/`)
Returns metadata only — NO description, NO hints.

| Field | Type | Notes |
|-------|------|-------|
| `id` | string | Challenge slug/ID |
| `name` | string | Display name |
| `author` | string | Challenge author |
| `difficulty` | integer | 1=Easy, 2=Medium, 3=Hard |
| `event` | object | `{id, name}` |
| `category` | object | `{id, name}` |
| `tags` | array | Challenge tags |
| `sponsors` | string/null | Sponsor info |
| `include_in_gym` | boolean | Available in gym |
| `rating_count` | integer | Total ratings |
| `positive_rating_count` | integer | Positive ratings |
| `user_solved` | integer | Count of people who solved it |
| `user_solved_during_events` | integer | Count of people who solved it during the event |
| `event_points` | integer | Points for this challenge |
| `solved_by_user` | boolean | Whether YOU solved it |
| `solved_by_team` | boolean | Whether your team solved it |
| `under_maintenance` | boolean | Currently unavailable |
| `bookmarked` | boolean | Your bookmark status |
| `errata` | string/null | Known corrections |
| `active_assignments` | array | |
| `retired` | boolean | Challenge retired |

### `launch_instance` / `get_instance` response (`/api/challenges/<id>/instance/`)
Returns instance info WITH description and hints (hints stripped by default).

| Field | Type | Notes |
|-------|------|-------|
| `id` | integer | Instance ID |
| `status` | string | `starting`, `restarting`, `running`, etc. |
| `description` | string | Full challenge description |
| `hints` | array of strings | **Stripped by default** — replaced with count message |
| `endpoints` | array | Connection info (host, port, protocol) |
| `expires_in` | string | Time remaining before instance expires |
| `on_demand` | boolean | Whether instance is on-demand |

### `submit_flag` response (`POST /api/submissions/`)
Request: `{challenge: string, flag: string}`

| Field | Type | Notes |
|-------|------|-------|
| `user` | integer | Your user ID |
| `challenge` | integer | Challenge ID (numeric) |
| `flag` | string | The flag you submitted |
| `correct` | boolean | **true** = solved, **false** = wrong flag |
| `historical` | boolean | true if you already submitted this flag before |

**Check the `correct` field** to determine success. If `correct: true`, the challenge is solved. If `correct: false`, your flag is wrong — re-examine your approach.

## Asking the User for Help (sudo / permissions)
- If a command requires `sudo` or elevated privileges and you don't have access:
  1. Try at least 2-3 workarounds first (alternative tools, different approaches, user-space alternatives)
  2. If no workaround works, ASK the user to run the command for you
  3. When asking, ALWAYS explain:
     - **What command** you need them to run (exact command)
     - **What it does** (plain English explanation)
     - **Why you need it** (what you're trying to achieve for the challenge)
  4. NEVER silently skip a step because you lack permissions — escalate to the user

## Cleanup (REQUIRED)
After every challenge — solved or abandoned:
- Stop the instance with `picoctf_stop_instance`
- Delete downloaded challenge files: `rm -f ~/picoctf_files/<files_from_this_challenge>`
- Remove any temporary scripts, compiled binaries, or output files you created during solving
- Do NOT delete files from other challenges or system files

## Do NOT
- Do NOT request hints on the first attempt — try to solve without them
- Do NOT search the internet for solutions or writeups
- Do NOT call `get_challenge` after `launch_instance` — the instance response has everything
- Do NOT use category display names — always use numeric IDs
- Do NOT pass category/difficulty as strings — always integers
- Do NOT pass challenge_id as an integer — always string
