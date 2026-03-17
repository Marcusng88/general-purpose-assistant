import Link from "next/link";

export default function NotFound() {
  return (
    <div className="flex flex-col items-center justify-center h-screen bg-[#0f0f0f] text-[#e5e5e5] gap-4">
      <h2 className="text-4xl font-bold text-indigo-500">404</h2>
      <p className="text-[#888]">Page not found.</p>
      <Link
        href="/"
        className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-sm transition-colors"
      >
        Go home
      </Link>
    </div>
  );
}
