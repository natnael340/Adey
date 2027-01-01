"use client";

export default function DashboardError() {
  return (
    <div role="alert" className="space-y-3 rounded-xl bg-white p-6">
      <p>Could not load this page. Check your connection and try again.</p>
      <button className="text-blue-700 underline" onClick={() => window.location.reload()}>
        Reload page
      </button>
    </div>
  );
}
