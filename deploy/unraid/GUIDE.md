# Setting up the Mealie connector

This puts the connector on Unraid at a public address such as
`https://mealie-mcp.example.com`, so you can use it from the Claude app on your
phone. Replace `example.com`, `<unraid-ip>` and the ports with your own values
throughout. It takes about 20 minutes. Do the
steps in order and check each result before going on.

What you need: admin access to Mealie, a shell on Unraid, Cloudflare, Nginx
Proxy Manager, and the Claude app.

## 1. Take a Mealie backup

Mealie keeps no history of recipe changes, so take a backup first.

1. In Mealie, go to **Settings → Admin → Backups**.
2. Click **Create**.

✅ A new backup appears in the list with today's date.

## 2. Create the "Claude" Mealie user and its API token

1. In Mealie, go to **Settings → Admin → Users → Create user**:
   - Username **claude**, full name **Claude**, an email (for example `claude@example.com`; it is never mailed), and a password.
   - Use the same group and household as your own account.
   - Leave **Administrator** off and turn **Can organize** on. Leave "Can invite" and "Can manage" off.
2. Open a private browser window and log in to Mealie as **claude**.
3. Go to **Profile → API Tokens**, name the token `claude-connector`, and click **Generate**.
4. Copy the token. Mealie shows it only once.

✅ You have a long token string. Close the private window.

Why a separate user: Claude does everything as this user. Without admin rights
it can't reach Mealie's admin pages, but it can edit recipes and create foods,
units and tags.

## 3. Install the connector on Unraid

In a terminal on Unraid:

```bash
mkdir -p /mnt/user/appdata/mealie-mcp && cd /mnt/user/appdata/mealie-mcp
curl -L https://github.com/Droxx/mealie-mcp/archive/refs/tags/v0.2.0.tar.gz | tar xz
ln -sfn mealie-mcp-0.2.0 src
cp src/deploy/unraid/docker-compose.yml src/deploy/unraid/.env.example .
cp .env.example .env
nano .env
```

In `.env`, set `MEALIE_URL`, `MEALIE_PUBLIC_URL`, `PUBLIC_URL` and
`MCP_HOST_PORT` to your own addresses, then fill in two values:
- `MEALIE_API_TOKEN`: the token from step 2.
- `MCP_LOGIN_PASSWORD`: 40 or more random characters, generated in your
  password manager. You'll copy and paste it on your phone in step 7, so length
  costs nothing. The login page's lockout can be fooled, so this length is the
  real protection.

Then build and start it:

```bash
docker compose up -d --build
curl -s localhost:8000/healthz    # or the MCP_HOST_PORT you chose
```

✅ The last command prints `{"ok":true,"mealie":"reachable"}`.

The build adds about 250 MB to Unraid's Docker image file. The connector's own
data (login tokens, a few KB) lives in `/mnt/user/appdata/mealie-mcp/data`.

## 4. Cloudflare: add the hostname

1. In **DNS → Records**, add a record named **mealie-mcp**. Use the same type
   and target as your Mealie record, with **Proxied** (orange cloud) on.
2. In **Security → WAF**, check your custom rules. Anthropic's servers call
   this hostname from `160.79.104.0/21`. If a rule blocks by country or IP, add
   an exception for that range on this hostname, for example
   `and not (ip.src in {160.79.104.0/21} and http.host eq "mealie-mcp.example.com")`.
   You yourself must also be able to reach it from your phone, for the login page.
3. Leave **Bot Fight Mode** as it is for your Mealie host. Anthropic's servers call
   `/register`, `/token` and `/mcp`; if they get blocked, the Claude app says
   it can't connect (see Troubleshooting).

✅ `mealie-mcp.example.com` shows up as a proxied record.

## 5. Nginx Proxy Manager: add a proxy host

Go to **Hosts → Proxy Hosts → Add Proxy Host**:
- **Details:**
  - Domain name `mealie-mcp.example.com`
  - Scheme `http`, forward host `<unraid-ip>`, forward port `8000` (your `MCP_HOST_PORT`)
  - Block Common Exploits on
- **SSL:** the same set-up as your Mealie host (the same certificate, or
  request a new one for this name), with Force SSL on.
- **Advanced**, paste:
  ```nginx
  proxy_buffering off;
  proxy_read_timeout 300s;
  proxy_send_timeout 300s;
  ```

Don't add an Access List. The login page must open on your phone.

## 6. Check it from your phone

On your phone, with Wi-Fi off, open
`https://mealie-mcp.example.com/healthz`.

✅ It shows `{"ok":true,"mealie":"reachable"}`.

## 7. Add the connector in the Claude app

1. Go to **Settings → Connectors → Add custom connector**.
2. Name it **Mealie**.
3. Set the URL to `https://mealie-mcp.example.com/mcp`.
4. Leave the OAuth client ID and secret empty.
5. Tap **Add**, then **Connect**. A page titled "Connect Claude to Mealie"
   opens. Paste the password from `.env` and tap **Allow access**.

If you block by country, do this from an allowed country, because that page
opens in your phone's browser. Connectors belong to your account, so it also
appears on claude.ai and the desktop app.

✅ The connector shows as connected. In a new chat, ask "Which recipes do I
have in Mealie with chicken?" and you get an answer from your own Mealie.

## 8. Add the "Save to Mealie" step to your recipe skill

Paste the section from `skill/save-to-mealie.md` (in this repo) into your
recipe-brainstorming skill in claude.ai, as described at the top of that file.

## Troubleshooting

Watch the logs on Unraid while you retry:

```bash
cd /mnt/user/appdata/mealie-mcp && docker compose logs -f
```

| What you see | Likely cause |
|---|---|
| The app says it can't connect, and the log shows nothing | The request never arrived: Cloudflare (WAF rules, Bot Fight Mode), DNS, or NPM. Check Cloudflare's **Security → Events** for blocked requests to `mealie-mcp`. |
| The log shows `invalid_redirect_uri` on `/register` | Claude used a callback that isn't in `MCP_ALLOWED_REDIRECT_URIS`. Add the URL from the log, then run `docker compose up -d`. |
| The log shows `401` on `/mcp` over and over after connecting | Disconnect and reconnect the connector in the app. If that doesn't help, delete `data/auth_state.json`, restart, and reconnect. |
| A tool result says `Mealie ... -> 403` | The Claude user lacks a permission. Check that "Can organize" is on. |
| `healthz` says Mealie is not reachable | `MEALIE_URL` is wrong, or Mealie is down. |

## Updating later

```bash
cd /mnt/user/appdata/mealie-mcp
curl -L https://github.com/Droxx/mealie-mcp/archive/refs/tags/vX.Y.Z.tar.gz | tar xz
ln -sfn mealie-mcp-X.Y.Z src
docker compose up -d --build
```

To cut off Claude's access: delete `data/auth_state.json` and run
`docker compose restart`. Revoking the token in Mealie also works.
