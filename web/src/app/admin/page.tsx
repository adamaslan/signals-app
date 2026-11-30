import { AdminRunHistory } from "@/components/AdminRunHistory";

export default function AdminPage() {
  return (
    <div className="max-w-2xl mx-auto space-y-6">
      <div>
        <a href="/" className="text-gray-500 hover:text-gray-300 text-sm">
          ← Home
        </a>
        <h1 className="text-3xl font-extrabold tracking-tight text-white mt-1">
          Admin
        </h1>
        <p className="text-gray-500 text-sm mt-1">
          Run history for this device&apos;s profile — universe scans,
          backtests, and single-ticker analyses. Stored locally in this
          browser; no account required.
        </p>
      </div>
      <AdminRunHistory />
    </div>
  );
}
