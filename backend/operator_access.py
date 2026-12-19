"""Keep camera streams and shared incident records restricted to operators."""

from hmac import compare_digest
from os import environ

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from itsdangerous import BadData, URLSafeTimedSerializer
from pydantic import BaseModel, Field
from starlette.requests import HTTPConnection


COOKIE = "__Host-sentinel-operator"
SESSION_AGE = 12 * 60 * 60
PUBLIC_ROUTES = {"/health", "/login"}

SIGN_IN = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sentinel AI V3 | Sign in</title>
<style>
body{background:#0a1120;color:#e5edf9;font:16px system-ui;margin:0;padding:18vh 24px 24px}
main{max-width:440px;margin:auto} label,input,button{display:block} input,button{margin:8px 0 18px;padding:10px}
input{width:min(100%,300px)} button{cursor:pointer} p{color:#bfcbdd}
</style>
<main>
<h1>Sentinel AI V3</h1>
<p>Enter the operator access code to open the camera and shared incident history.</p>
<form id="signin">
<label for="code">Operator access code</label>
<input id="code" type="password" name="operator_access_code" maxlength="128" required>
<button type="submit">Sign in</button>
</form>
<p id="feedback" role="alert"></p>
</main>
<script>
const form = document.getElementById('signin');
const feedback = document.getElementById('feedback');
form.addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = form.querySelector('button');
  button.disabled = true;
  feedback.textContent = '';
  try {
    const response = await fetch('/login', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({code: document.getElementById('code').value})
    });
    if (response.ok) location.replace('/');
    else feedback.textContent = response.status === 401 ? 'That access code is incorrect.' : 'Sign-in is unavailable.';
  } catch {
    feedback.textContent = 'Could not reach Sentinel AI.';
  } finally {
    button.disabled = false;
  }
});
</script>
</html>"""


class LoginInput(BaseModel):
    code: str = Field(min_length=1, max_length=128)


class OperatorGate:
    def __init__(self, app, signer):
        self.app = app
        self.signer = signer

    def authorized(self, connection):
        token = connection.cookies.get(COOKIE)
        if not token:
            return False
        try:
            return self.signer.loads(token, max_age=SESSION_AGE) == "operator"
        except BadData:
            return False

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind not in {"http", "websocket"} or (
            kind == "http" and scope["path"] in PUBLIC_ROUTES
        ):
            await self.app(scope, receive, send)
            return

        if self.authorized(HTTPConnection(scope)):
            await self.app(scope, receive, send)
            return
        if kind == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["path"] == "/":
            response = RedirectResponse("/login", status_code=303)
        else:
            response = JSONResponse({"detail": "Operator sign-in required"}, status_code=401)
        await response(scope, receive, send)


def install_operator_access(app, origin_allowed):
    # A missing credential prevents the cloud service from exposing stored incidents.
    code = environ["SENTINEL_ACCESS_CODE"].encode()
    key = environ["SENTINEL_SESSION_KEY"]
    if len(code) < 24 or len(key) < 32:
        raise RuntimeError("The Sentinel operator credentials need more entropy")
    signer = URLSafeTimedSerializer(key, salt="sentinel-operator")
    app.add_middleware(OperatorGate, signer=signer)

    @app.get("/login", include_in_schema=False)
    def login_page():
        return HTMLResponse(SIGN_IN, headers={"Cache-Control": "no-store"})

    @app.post("/login", include_in_schema=False)
    def login(payload: LoginInput, request: Request):
        if not origin_allowed(request):
            raise HTTPException(403, "Origin is not allowed")
        if not compare_digest(payload.code.encode(), code):
            raise HTTPException(401, "Invalid operator access code")
        response = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            COOKIE,
            signer.dumps("operator"),
            max_age=SESSION_AGE,
            httponly=True,
            secure=True,
            samesite="strict",
        )
        return response

    @app.post("/logout", include_in_schema=False)
    def logout(request: Request):
        if not origin_allowed(request):
            raise HTTPException(403, "Origin is not allowed")
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
        return response
