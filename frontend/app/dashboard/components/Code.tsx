"use client";

import { useState } from "react";

const Code = ({ code }: { code: string }) => {
  const [status, setStatus] = useState("Copy");
  const copyToClipboard = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setStatus("Copied");
    } catch {
      setStatus("Copy failed");
    }
  };
  return (
    <div className="bg-slate-900 text-white p-4 rounded-lg max-w-full overflow-hidden">
      <div className="flex justify-between items-center mb-2">
        <span className="text-xs text-slate-400 uppercase tracking-wider">Code</span>
        <button
          className="text-xs bg-slate-800 hover:bg-slate-700 text-slate-300 px-3 py-1.5 rounded-md transition-colors"
          onClick={copyToClipboard}
        >
          {status}
        </button>
      </div>
      {status === "Copy failed" && (
        <p role="alert">Select the code below and copy it manually.</p>
      )}
      <div className="overflow-x-auto">
        <pre className="text-sm text-slate-300 whitespace-pre-wrap break-all">
          <code>{code}</code>
        </pre>
      </div>
    </div>
  );
};

export default Code;
