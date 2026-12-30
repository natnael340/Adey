import Code from "./Code";

export default function EmbedInstruction({ identifier }: { identifier: string }) {
  return (
    <section className="space-y-4 rounded-2xl border border-slate-200/60 bg-white p-6 text-sm text-slate-600">
      <h2 className="text-lg font-semibold text-slate-900">Add chat to your website</h2>
      <p>
        <strong>1. Allow your website.</strong> Choose Edit Bot above. Under Allowed URLs,
        enter your website address once, for example https://www.example.com.
        Choose Update Bot. Adey saves two entries to cover the home page and all other pages.
        If you see Build Bot, click it.
      </p>
      <p>
        <strong>2. Open your website editor.</strong> Look for Custom Code in site settings.
        If someone manages your website, send them these instructions and all three pieces of code.
      </p>
      <p>
        <strong>3. Copy both lines below</strong> into the Header (also called Head or
        <code> &lt;head&gt;</code>) on every page where you want chat.
      </p>
      <Code code={`<meta name="adey_chat_id" content="${identifier}" />`} />
      <Code code={`<link rel="stylesheet" crossorigin href="https://s3.us-east-2.amazonaws.com/app.adeychatbot/static/chatbots/index.css" />`} />
      <p>
        <strong>4. Copy this last line</strong> into the Footer, just before
        <code> &lt;/body&gt;</code>.
      </p>
      <Code code={`<script type="module" crossorigin src="https://s3.us-east-2.amazonaws.com/app.adeychatbot/static/chatbots/index.js"></script>`} />
      <p>
        <strong>5. Publish and test.</strong> Save and publish your website. Open it in a
        private browser window. Check the chat bubble on your home page and another
        page, such as About, and send a test message.
        If chat does not work, check that the address in Allowed URLs matches the live
        site (including www if present) and that all three lines are in place.
      </p>
    </section>
  );
}
