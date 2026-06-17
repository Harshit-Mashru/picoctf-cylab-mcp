#!/usr/bin/env python3
"""
PicoCTF MCP Server v3 — API-based + Playwright for interactive actions.

Uses the CyLab Academy REST API for data (challenges, categories, submissions).
Uses Playwright only for login and interactive actions (launch instance, hints).

Setup:
    pip install requests playwright playwright-stealth
    playwright install chromium
    python3 picoctf_mcp_v3.py --login    # one-time: saves browser profile + cookies

API Endpoints discovered:
    GET  /api/categories                           → list categories
    GET  /api/challenges/?page=1&page_size=50&search=&category=  → list challenges
    GET  /api/challenges/<id>/                      → challenge detail
    POST /api/challenges/attempt/                   → submit flag
"""

import json
import os
import sys
import time

PICO_BASE = "https://learn.cylabacademy.org"
BROWSER_PROFILE = os.path.expanduser("~/.picoctf_browser_profile")
COOKIE_FILE = os.path.expanduser("~/.picoctf_api_cookies.json")
DOWNLOAD_DIR = os.path.expanduser("~/picoctf_files")

try:
    from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

try:
    from playwright_stealth import stealth_sync
    HAS_STEALTH = True
except ImportError:
    HAS_STEALTH = False

try:
    import requests as req_lib
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False


# ============================================================
# Browser helpers (login only)
# ============================================================

def _launch_args():
    return [
        "--disable-blink-features=AutomationControlled",
        "--no-sandbox",
        "--disable-dev-shm-usage",
    ]

def _user_agent():
    return "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

def _apply_stealth(page):
    if HAS_STEALTH:
        stealth_sync(page)
    else:
        page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            window.chrome = { runtime: {} };
        """)


# ============================================================
# Login & Cookie Management
# ============================================================

def login_interactive():
    """Open browser for manual login. Saves cookies for API use."""
    if not HAS_PLAYWRIGHT:
        print("Error: pip install playwright && playwright install chromium", file=sys.stderr)
        sys.exit(1)

    display = os.environ.get("DISPLAY")
    if not display:
        print("Error: No DISPLAY set. Run: export DISPLAY=:19", file=sys.stderr)
        sys.exit(1)

    print(f"Opening browser on DISPLAY={display}...", file=sys.stderr)
    print("1. Clear Cloudflare verification", file=sys.stderr)
    print("2. Login with your credentials", file=sys.stderr)
    print("3. Navigate to /library and wait for challenges to load", file=sys.stderr)
    print("4. Press Enter here", file=sys.stderr)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=BROWSER_PROFILE,
            headless=False,
            args=_launch_args(),
            user_agent=_user_agent(),
        )
        page = context.new_page()
        _apply_stealth(page)
        page.goto(f"{PICO_BASE}/login", wait_until="domcontentloaded")

        input("\nPress Enter after logging in and browsing to /library...")

        # Extract cookies for API use
        cookies = context.cookies()
        _save_cookies(cookies)

        context.close()

    print(f"Cookies saved to {COOKIE_FILE}", file=sys.stderr)
    print(f"Browser profile saved to {BROWSER_PROFILE}", file=sys.stderr)


def _save_cookies(cookies):
    """Save cookies from Playwright context for requests-based API calls."""
    cookie_list = []
    for c in cookies:
        cookie_list.append({
            "name": c["name"],
            "value": c["value"],
            "domain": c["domain"],
            "path": c.get("path", "/"),
        })
    with open(COOKIE_FILE, "w") as f:
        json.dump(cookie_list, f, indent=2)
    os.chmod(COOKIE_FILE, 0o600)


def _load_cookie_jar():
    """Load cookies into a requests session."""
    if not os.path.exists(COOKIE_FILE):
        return None
    session = req_lib.Session()
    session.headers.update({"User-Agent": _user_agent()})

    with open(COOKIE_FILE) as f:
        cookies = json.load(f)
    for c in cookies:
        session.cookies.set(c["name"], c["value"], domain=c["domain"], path=c["path"])
    return session


# ============================================================
# API Client
# ============================================================

class PicoCTFAPI:
    """Calls CyLab Academy REST API through Playwright's browser context.

    Uses Playwright to make API requests instead of the requests library.
    This bypasses Cloudflare because Playwright uses a real browser TLS/HTTP stack.
    """

    def __init__(self, browser_tools):
        self.browser = browser_tools

    def _ensure_page(self, page):
        """Navigate to /library to establish React auth context.
        API calls via fetch() from this page inherit all auth headers."""
        page.goto(PICO_BASE + "/library", wait_until="domcontentloaded", timeout=20000)
        time.sleep(3)

    def _get_json(self, endpoint, params=None):
        """Make a GET request via browser's fetch() with full auth context."""
        page = self.browser._new_page()
        try:
            self._ensure_page(page)

            url = PICO_BASE + endpoint
            if params:
                import urllib.parse
                query = urllib.parse.urlencode({k: v for k, v in params.items() if v})
                url += ("&" if "?" in url else "?") + query

            result = page.evaluate("""
            async (url) => {
                try {
                    const resp = await fetch(url, {credentials: 'include'});
                    const text = await resp.text();
                    try {
                        return {status: resp.status, data: JSON.parse(text)};
                    } catch {
                        return {status: resp.status, text: text.substring(0, 3000)};
                    }
                } catch (e) {
                    return {error: e.message};
                }
            }
            """, url)

            if result.get("error"):
                return {"error": result["error"]}
            if result.get("status") == 200:
                return result.get("data", result)
            return {"error": f"HTTP {result.get('status')}", "body": result.get("text", "")[:500]}
        except Exception as e:
            return {"error": str(e)}
        finally:
            page.close()

    def _post_json(self, endpoint, data=None):
        """Make a POST request via browser's fetch() with full auth context."""
        page = self.browser._new_page()
        try:
            self._ensure_page(page)

            result = page.evaluate("""
            async (args) => {
                try {
                    const csrfToken = document.cookie.split(';')
                        .map(c => c.trim())
                        .find(c => c.startsWith('csrftoken='));
                    const csrf = csrfToken ? csrfToken.split('=')[1] : '';

                    const resp = await fetch(args.url, {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/json',
                            'X-CSRFToken': csrf,
                            'Referer': args.base,
                        },
                        credentials: 'include',
                        body: JSON.stringify(args.data),
                    });
                    const text = await resp.text();
                    try {
                        return {status: resp.status, data: JSON.parse(text)};
                    } catch {
                        return {status: resp.status, text: text.substring(0, 1000)};
                    }
                } catch (e) {
                    return {error: e.message};
                }
            }
            """, {"url": PICO_BASE + endpoint, "data": data or {}, "base": PICO_BASE})

            if result.get("error"):
                return {"error": result["error"]}
            return result.get("data", result)
        except Exception as e:
            return {"error": str(e)}
        finally:
            page.close()

    def _put_json(self, endpoint):
        """Make a PUT request via browser's fetch()."""
        page = self.browser._new_page()
        try:
            self._ensure_page(page)
            result = page.evaluate("""
            async (args) => {
                try {
                    const csrfToken = document.cookie.split(';')
                        .map(c => c.trim())
                        .find(c => c.startsWith('csrftoken='));
                    const csrf = csrfToken ? csrfToken.split('=')[1] : '';
                    const resp = await fetch(args.url, {
                        method: 'PUT',
                        headers: {
                            'Content-Type': 'application/json',
                            'X-CSRFToken': csrf,
                            'Referer': args.base,
                        },
                        credentials: 'include',
                    });
                    const text = await resp.text();
                    try {
                        return {status: resp.status, data: JSON.parse(text)};
                    } catch {
                        return {status: resp.status, text: text.substring(0, 500)};
                    }
                } catch (e) {
                    return {error: e.message};
                }
            }
            """, {"url": PICO_BASE + endpoint, "base": PICO_BASE})
            return result.get("data", result)
        except Exception as e:
            return {"error": str(e)}
        finally:
            page.close()

    def _delete_json(self, endpoint):
        """Make a DELETE request via browser's fetch()."""
        page = self.browser._new_page()
        try:
            self._ensure_page(page)
            result = page.evaluate("""
            async (args) => {
                try {
                    const csrfToken = document.cookie.split(';')
                        .map(c => c.trim())
                        .find(c => c.startsWith('csrftoken='));
                    const csrf = csrfToken ? csrfToken.split('=')[1] : '';
                    const resp = await fetch(args.url, {
                        method: 'DELETE',
                        headers: {
                            'X-CSRFToken': csrf,
                            'Referer': args.base,
                        },
                        credentials: 'include',
                    });
                    const text = await resp.text();
                    try {
                        return {status: resp.status, data: JSON.parse(text)};
                    } catch {
                        return {status: resp.status, text: text.substring(0, 500)};
                    }
                } catch (e) {
                    return {error: e.message};
                }
            }
            """, {"url": PICO_BASE + endpoint, "base": PICO_BASE})
            return result.get("data", result)
        except Exception as e:
            return {"error": str(e)}
        finally:
            page.close()

    def check_session(self):
        result = self._get_json("/api/_allauth/browser/v1/auth/session")
        if isinstance(result, dict) and "data" in result:
            user = result["data"].get("user", {})
            return {
                "logged_in": True,
                "username": user.get("username"),
                "email": user.get("email"),
            }
        # Fallback: try categories endpoint
        result = self._get_json("/api/categories")
        if isinstance(result, list) or (isinstance(result, dict) and "error" not in result):
            return {"logged_in": True}
        return {"logged_in": False, "error": result.get("error", str(result))}

    def list_categories(self):
        return self._get_json("/api/categories")

    def list_difficulties(self):
        return [
            {"id": 1, "name": "Easy"},
            {"id": 2, "name": "Medium"},
            {"id": 3, "name": "Hard"},
        ]

    def list_events(self, has_ended=None, has_gym_challenges=None):
        params = {"page_size": 100}
        if has_ended is not None:
            params["has_ended"] = "true" if has_ended else "false"
        if has_gym_challenges is not None:
            params["has_gym_challenges"] = "true" if has_gym_challenges else "false"
        return self._get_json("/api/events/", params=params)

    def list_challenges(self, page=1, page_size=50, search="", category="",
                        difficulty="", event="", hide_solved=False,
                        bookmarked=False, assigned=False, retired=False):
        params = {
            "page": page,
            "page_size": page_size,
        }
        if search:
            params["search"] = search
        if category:
            params["category"] = category
        if difficulty:
            params["difficulty"] = difficulty
        if event:
            params["event"] = event
        if hide_solved:
            params["hide_solved"] = "true"
        if bookmarked:
            params["bookmarked"] = "true"
        if assigned:
            params["assigned"] = "true"
        if retired:
            params["retired"] = "true"
        return self._get_json("/api/challenges/", params=params)

    def get_challenge(self, challenge_id):
        return self._get_json(f"/api/challenges/{challenge_id}/")

    def _strip_hints(self, result):
        """Remove hints from response unless explicitly requested."""
        if isinstance(result, dict) and "hints" in result:
            hint_count = len(result["hints"]) if isinstance(result["hints"], list) else 0
            result = dict(result)
            result["hints"] = f"[{hint_count} hints available — use show_hints=true to reveal]"
        return result

    def launch_instance(self, challenge_id, show_hints=False):
        """PUT to start, then poll GET until running."""
        self._put_json(f"/api/challenges/{challenge_id}/instance/")

        for attempt in range(12):
            time.sleep(5)
            result = self._get_json(f"/api/challenges/{challenge_id}/instance/")
            if isinstance(result, dict):
                status = result.get("status", "")
                if status == "running":
                    return result if show_hints else self._strip_hints(result)
                elif status in ("starting", "restarting"):
                    continue
                elif "error" in result:
                    return result
            else:
                return result

        return {"status": "timeout", "note": "Try get_instance in 30 seconds."}

    def get_instance(self, challenge_id, show_hints=False):
        """Get current instance status and connection info."""
        result = self._get_json(f"/api/challenges/{challenge_id}/instance/")
        return result if show_hints else self._strip_hints(result)

    def stop_instance(self, challenge_id):
        """Stop a running instance."""
        return self._delete_json(f"/api/challenges/{challenge_id}/instance/")

    def submit_flag(self, challenge_id, flag):
        return self._post_json("/api/submissions/", {
            "challenge": challenge_id,
            "flag": flag,
        })

    def get_stats(self):
        """Get gym stats — problems available, solved, by difficulty, by category."""
        return self._get_json("/api/gym/stats")

    def get_user_info(self):
        """Get current user info — username, email, verification status."""
        result = self._get_json("/api/_allauth/browser/v1/auth/session")
        if isinstance(result, dict) and "data" in result:
            user = result["data"].get("user", {})
            return {
                "username": user.get("username"),
                "email": user.get("email"),
                "display_name": user.get("display_name"),
                "is_verified": user.get("is_verified"),
                "id": user.get("id"),
            }
        return result

    def bookmark_challenge(self, challenge_id):
        """Bookmark a challenge."""
        return self._put_json(f"/api/challenges/{challenge_id}/bookmark/")

    def unbookmark_challenge(self, challenge_id):
        """Remove bookmark from a challenge."""
        return self._delete_json(f"/api/challenges/{challenge_id}/bookmark/")

    def download_file(self, url, filename=None):
        os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        if not filename:
            filename = url.split("/")[-1].split("?")[0] or "challenge_file"
        filepath = os.path.join(DOWNLOAD_DIR, filename)

        page = self.browser._new_page()
        try:
            if not url.startswith("http"):
                url = PICO_BASE + url

            # Try Playwright download
            try:
                with page.expect_download(timeout=15000) as dl:
                    page.goto(url)
                download = dl.value
                download.save_as(filepath)
                return {"saved_to": filepath, "filename": filename, "size": os.path.getsize(filepath)}
            except Exception:
                pass

            # Fallback: save response body
            resp = page.goto(url, timeout=15000)
            if resp and resp.ok:
                body = resp.body()
                with open(filepath, "wb") as f:
                    f.write(body)
                return {"saved_to": filepath, "filename": filename, "size": len(body)}

            return {"error": f"Download failed: HTTP {resp.status if resp else 'no response'}"}
        except Exception as e:
            return {"error": str(e)}
        finally:
            page.close()


# ============================================================
# Playwright Tools (for interactive actions only)
# ============================================================

class PicoCTFBrowser:
    """Uses Playwright for actions that require clicking buttons (launch instance, hints)."""

    def __init__(self):
        self._pw = None
        self._context = None

    def _ensure_browser(self):
        if self._context is None:
            self._pw = sync_playwright().start()
            self._context = self._pw.chromium.launch_persistent_context(
                user_data_dir=BROWSER_PROFILE,
                headless=True,
                args=_launch_args(),
                user_agent=_user_agent(),
            )

    def _new_page(self):
        self._ensure_browser()
        page = self._context.new_page()
        _apply_stealth(page)
        return page

    def launch_instance(self, challenge_url):
        page = self._new_page()
        try:
            if not challenge_url.startswith("http"):
                challenge_url = PICO_BASE + challenge_url

            page.goto(challenge_url, wait_until="domcontentloaded", timeout=20000)
            time.sleep(3)

            # Find and click Launch/Start button
            for sel in [
                'button:has-text("Launch")', 'button:has-text("Start")',
                'button:has-text("launch")', 'button:has-text("start")',
                'button:has-text("Instance")', '[class*="launch"]',
            ]:
                try:
                    btn = page.query_selector(sel)
                    if btn and btn.is_visible():
                        btn.click()
                        time.sleep(10)  # wait for instance
                        break
                except Exception:
                    continue

            # Extract connection info
            text = page.evaluate("() => document.body.innerText")
            import re
            nc_match = re.search(r'(nc\s+\S+\s+\d+)', text)
            ssh_match = re.search(r'(ssh\s+\S+@\S+)', text)
            url_match = re.search(r'(https?://\S+:\d+)', text)

            return {
                "nc": nc_match.group(1) if nc_match else "",
                "ssh": ssh_match.group(1) if ssh_match else "",
                "url": url_match.group(1) if url_match else "",
                "page_text": text[:3000],
            }
        except Exception as e:
            return {"error": str(e)}
        finally:
            page.close()

    def get_hints(self, challenge_url):
        page = self._new_page()
        try:
            if not challenge_url.startswith("http"):
                challenge_url = PICO_BASE + challenge_url

            page.goto(challenge_url, wait_until="domcontentloaded", timeout=20000)
            time.sleep(3)

            # Click hint buttons/expandables
            for sel in [
                'button:has-text("Hint")', 'button:has-text("hint")',
                '[class*="hint"]', '[class*="accordion"]',
                'details summary',
            ]:
                try:
                    elements = page.query_selector_all(sel)
                    for el in elements:
                        if el.is_visible():
                            el.click()
                            time.sleep(0.5)
                except Exception:
                    continue

            time.sleep(2)

            # Extract hints
            hints = page.evaluate("""
            () => {
                const hints = [];
                document.querySelectorAll('[class*="hint"] p, [class*="hint"] li, details p, [class*="accordion"] p').forEach(h => {
                    const text = h.innerText.trim();
                    if (text.length > 3 && text.length < 500) hints.push(text);
                });
                if (hints.length === 0) {
                    // Fallback: look for any expanded content
                    document.querySelectorAll('details[open] *, [class*="expanded"] *').forEach(el => {
                        const text = el.innerText.trim();
                        if (text.length > 10 && text.length < 500) hints.push(text);
                    });
                }
                return hints;
            }
            """)

            return {"hints": hints}
        except Exception as e:
            return {"error": str(e)}
        finally:
            page.close()

    def stop_instance(self, challenge_url):
        page = self._new_page()
        try:
            if not challenge_url.startswith("http"):
                challenge_url = PICO_BASE + challenge_url

            page.goto(challenge_url, wait_until="domcontentloaded", timeout=20000)
            time.sleep(3)

            for sel in [
                'button:has-text("Stop")', 'button:has-text("stop")',
                'button:has-text("Terminate")', 'button:has-text("terminate")',
            ]:
                try:
                    btn = page.query_selector(sel)
                    if btn and btn.is_visible():
                        btn.click()
                        time.sleep(3)
                        return {"status": "stopped"}
                except Exception:
                    continue

            return {"error": "Could not find Stop button"}
        except Exception as e:
            return {"error": str(e)}
        finally:
            page.close()

    def close(self):
        if self._context:
            self._context.close()
        if self._pw:
            self._pw.stop()


# ============================================================
# Tool Definitions
# ============================================================

TOOLS = [
    {
        "name": "picoctf_check_session",
        "description": "Check if the PicoCTF/CyLab Academy session is valid.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "picoctf_list_categories",
        "description": "List all challenge categories with their IDs. Use the ID to filter challenges by category.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "picoctf_list_difficulties",
        "description": "List difficulty levels. Hardcoded: 1=Easy, 2=Medium, 3=Hard. Omit to get all difficulties.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "picoctf_list_events",
        "description": "List events/competitions with their IDs. Use the ID to filter challenges by event.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "has_ended": {"type": "boolean", "description": "Optional: filter by ended events (default: true)"},
                "has_gym_challenges": {"type": "boolean", "description": "Optional: filter events that have gym challenges (default: true)"},
            },
        },
    },
    {
        "name": "picoctf_list_challenges",
        "description": "List PicoCTF challenges. All filters are optional — omit them to get all challenges. Use list_categories/list_difficulties/list_events to get valid IDs for filtering.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {"type": "integer", "description": "Optional: category ID from list_categories"},
                "difficulty": {"type": "integer", "description": "Optional: 1=Easy, 2=Medium, 3=Hard. Omit for all."},
                "event": {"type": "integer", "description": "Optional: event ID from list_events"},
                "search": {"type": "string", "description": "Optional: search by challenge name"},
                "hide_solved": {"type": "boolean", "description": "Optional: hide already solved challenges", "default": False},
                "bookmarked": {"type": "boolean", "description": "Optional: show only bookmarked challenges", "default": False},
                "assigned": {"type": "boolean", "description": "Optional: show only assigned challenges", "default": False},
                "retired": {"type": "boolean", "description": "Optional: show retired challenges", "default": False},
                "page": {"type": "integer", "description": "Page number (default 1)", "default": 1},
                "page_size": {"type": "integer", "description": "Results per page (default 50)", "default": 50},
            },
        },
    },
    {
        "name": "picoctf_get_challenge",
        "description": "Get challenge details by ID — description, category, difficulty, points. Does not include hints (use launch_instance or get_hints for hints).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "challenge_id": {"type": "string", "description": "Challenge ID"},
            },
            "required": ["challenge_id"],
        },
    },
    {
        "name": "picoctf_download",
        "description": "Download a challenge file to ~/picoctf_files/.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "File download URL"},
                "filename": {"type": "string", "description": "Save as filename (optional)"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "picoctf_submit_flag",
        "description": "Submit a flag for a PicoCTF challenge.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "challenge_id": {"type": "integer", "description": "Numeric challenge ID"},
                "flag": {"type": "string", "description": "The flag (e.g., picoCTF{...})"},
            },
            "required": ["challenge_id", "flag"],
        },
    },
    {
        "name": "picoctf_launch_instance",
        "description": "Start challenge instance. Polls until running. Returns description, endpoints, expiry. Hints hidden by default — set show_hints=true only if stuck.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "challenge_id": {"type": "string", "description": "Challenge ID"},
                "show_hints": {"type": "boolean", "description": "Show hints (default: false)", "default": False},
            },
            "required": ["challenge_id"],
        },
    },
    {
        "name": "picoctf_get_instance",
        "description": "Get instance status and connection info. Hints hidden by default.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "challenge_id": {"type": "string", "description": "Challenge ID"},
                "show_hints": {"type": "boolean", "description": "Show hints (default: false)", "default": False},
            },
            "required": ["challenge_id"],
        },
    },
    {
        "name": "picoctf_stop_instance",
        "description": "Stop a running challenge instance.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "challenge_id": {"type": "string", "description": "Challenge ID"},
            },
            "required": ["challenge_id"],
        },
    },
    {
        "name": "picoctf_get_hints",
        "description": "Get hints for a challenge from its running instance. Use ONLY when stuck. Requires an active instance.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "challenge_id": {"type": "string", "description": "Challenge ID"},
            },
            "required": ["challenge_id"],
        },
    },
    {
        "name": "picoctf_get_stats",
        "description": "Get gym statistics — total problems available, solved count, breakdown by difficulty and category.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "picoctf_get_user",
        "description": "Get current logged-in user info — username, email, ID.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "picoctf_bookmark",
        "description": "Bookmark a challenge to save it for later.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "challenge_id": {"type": "string", "description": "Challenge ID to bookmark"},
            },
            "required": ["challenge_id"],
        },
    },
    {
        "name": "picoctf_unbookmark",
        "description": "Remove bookmark from a challenge.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "challenge_id": {"type": "string", "description": "Challenge ID to unbookmark"},
            },
            "required": ["challenge_id"],
        },
    },
]


# ============================================================
# MCP Protocol
# ============================================================

def send_response(msg_id, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "result": result}) + "\n")
    sys.stdout.flush()

def send_error(msg_id, code, message):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}) + "\n")
    sys.stdout.flush()


def run_mcp():
    if not HAS_PLAYWRIGHT:
        print("Error: pip install playwright && playwright install chromium", file=sys.stderr)
        sys.exit(1)
    if not os.path.exists(BROWSER_PROFILE):
        print(f"Error: No browser profile. Run: python3 {sys.argv[0]} --login", file=sys.stderr)
        sys.exit(1)

    print("PicoCTF MCP Server v3 started (Playwright-routed API)", file=sys.stderr)

    browser = PicoCTFBrowser()
    api = PicoCTFAPI(browser)

    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue

            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                send_error(None, -32700, "Parse error")
                continue

            msg_id = msg.get("id")
            method = msg.get("method", "")
            params = msg.get("params", {})

            try:
                if method == "initialize":
                    send_response(msg_id, {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": "picoctf-mcp", "version": "3.0.0"},
                    })
                elif method == "notifications/initialized":
                    pass
                elif method == "tools/list":
                    send_response(msg_id, {"tools": TOOLS})
                elif method == "tools/call":
                    name = params.get("name", "")
                    args = params.get("arguments", {})

                    # API-based tools (fast, no browser)
                    if name == "picoctf_check_session":
                        result = api.check_session()
                    elif name == "picoctf_list_categories":
                        result = api.list_categories()
                    elif name == "picoctf_list_difficulties":
                        result = api.list_difficulties()
                    elif name == "picoctf_list_events":
                        result = api.list_events(
                            has_ended=args.get("has_ended"),
                            has_gym_challenges=args.get("has_gym_challenges"),
                        )
                    elif name == "picoctf_list_challenges":
                        result = api.list_challenges(
                            page=args.get("page", 1),
                            page_size=args.get("page_size", 50),
                            search=args.get("search", ""),
                            category=args.get("category", ""),
                            difficulty=args.get("difficulty", ""),
                            event=args.get("event", ""),
                            hide_solved=args.get("hide_solved", False),
                            bookmarked=args.get("bookmarked", False),
                            assigned=args.get("assigned", False),
                            retired=args.get("retired", False),
                        )
                    elif name == "picoctf_get_challenge":
                        result = api.get_challenge(args["challenge_id"])
                    elif name == "picoctf_download":
                        result = api.download_file(args["url"], args.get("filename"))
                    elif name == "picoctf_submit_flag":
                        result = api.submit_flag(args["challenge_id"], args["flag"])
                    elif name == "picoctf_launch_instance":
                        result = api.launch_instance(args["challenge_id"], show_hints=args.get("show_hints", False))
                    elif name == "picoctf_get_instance":
                        result = api.get_instance(args["challenge_id"], show_hints=args.get("show_hints", False))
                    elif name == "picoctf_stop_instance":
                        result = api.stop_instance(args["challenge_id"])
                    elif name == "picoctf_get_hints":
                        result = api.get_instance(args["challenge_id"], show_hints=True)
                    elif name == "picoctf_get_stats":
                        result = api.get_stats()
                    elif name == "picoctf_get_user":
                        result = api.get_user_info()
                    elif name == "picoctf_bookmark":
                        result = api.bookmark_challenge(args["challenge_id"])
                    elif name == "picoctf_unbookmark":
                        result = api.unbookmark_challenge(args["challenge_id"])
                    else:
                        result = {"error": f"Unknown tool: {name}"}

                    send_response(msg_id, {
                        "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                    })
                else:
                    send_error(msg_id, -32601, f"Unknown method: {method}")
            except Exception as e:
                send_error(msg_id, -32603, f"Error: {e}")
    finally:
        browser.close()


# ============================================================
# CLI
# ============================================================

if __name__ == "__main__":
    if "--login" in sys.argv:
        login_interactive()
    elif "--test" in sys.argv:
        browser = PicoCTFBrowser()
        api = PicoCTFAPI(browser)
        result = api.check_session()
        print(json.dumps(result, indent=2))
        browser.close()
    elif "--categories" in sys.argv:
        browser = PicoCTFBrowser()
        api = PicoCTFAPI(browser)
        result = api.list_categories()
        print(json.dumps(result, indent=2))
        browser.close()
    elif "--challenges" in sys.argv:
        browser = PicoCTFBrowser()
        api = PicoCTFAPI(browser)
        category = ""
        search = ""
        for i, arg in enumerate(sys.argv):
            if arg == "--category" and i + 1 < len(sys.argv):
                category = sys.argv[i + 1]
            if arg == "--search" and i + 1 < len(sys.argv):
                search = sys.argv[i + 1]
        result = api.list_challenges(category=category, search=search)
        print(json.dumps(result, indent=2))
        browser.close()
    elif "--challenge" in sys.argv:
        idx = sys.argv.index("--challenge")
        if idx + 1 < len(sys.argv):
            browser = PicoCTFBrowser()
            api = PicoCTFAPI(browser)
            result = api.get_challenge(sys.argv[idx + 1])
            print(json.dumps(result, indent=2))
            browser.close()
    else:
        run_mcp()
