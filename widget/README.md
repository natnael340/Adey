# Adey website widget

The chat bubble customers put on their site. It loads its look, language, greeting and position from the assistant's
settings and draws itself in a shadow root, so it and the page cannot change each other's styles.

Customers paste this once and never change it:

```html
<meta name="adey_chat_id" content="ASSISTANT-ID" />
<script type="module" crossorigin src="https://s3.us-east-2.amazonaws.com/app.adeychatbot/static/chatbots/index.js"></script>
```

Older snippets also link `index.css` from the same folder. The widget does not need it, but the file must keep existing.

## Develop

```bash
npm install
npm run dev     # put an assistant id in index.html; expects the API on localhost:8000 (.env.development)
npm test
npm run build
```

`http://localhost:5173/` must be in the assistant's allowed URLs.

## Release

1. Raise `version` in `package.json` in the same PR as the change. Without a new version nothing is released.
2. When it reaches `main`, CI deploys the backend and then runs `release.sh`. That stores the build under
   `static/chatbots/<version>/` for good and copies it over the two files the snippets load.

Browsers keep the live files for five minutes, so every site has the new version soon after. To see which version a
site runs, look at `<adey-widget data-version="...">` on the page.

Once the version is reserved, CI skips it even if the live copy or check failed. To retry that copy or
to go back, run `./release.sh 1.0.0` with AWS credentials that can write to `static/chatbots/`.

If you roll back to a backend without message IDs, roll back the widget with it to prevent duplicate sends on reconnect.

CI needs the secrets `WIDGET_AWS_ACCESS_KEY_ID` and `WIDGET_AWS_SECRET_ACCESS_KEY` for a user that may only
`s3:PutObject` on `app.adeychatbot/static/chatbots/*`.

## Chat delivery

The widget keeps pending turns in session storage until the server confirms a team handoff or returns the
checked answer. If storage is blocked, pending turns survive network changes while the page stays open.
Reconnects reuse the same client ID and request messages after the last history snapshot. Released widgets
can still send messages without IDs.

Citation checks can reject the entire draft, so the widget shows typing during generation and progressively
reveals the checked answer. Reduced motion shows it immediately. Replies support bare HTTP(S) URLs,
`[Shop](https://example.org)`, `[button: Order](https://example.org/order)` and
`![Cup](https://example.org/cup.png)`. HTML is displayed as text.
