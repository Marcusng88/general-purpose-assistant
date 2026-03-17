"use client";

import { useEffect } from "react";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <html lang="en">
      <body className="antialiased">
        <div className="flex flex-col items-center justify-center h-screen bg-[#0f0f0f] text-[#e5e5e5] gap-4">
          <h2 className="text-xl font-semibold">Critical error</h2>
          <p className="text-sm text-[#888]">{error.message ?? "A critical error occurred."}</p>
          <button
            onClick={reset}
            className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-sm transition-colors"
          >
            Try again
          </button>
        </div>
      </body>
    </html>
  );
}
