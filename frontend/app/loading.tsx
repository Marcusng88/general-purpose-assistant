export default function Loading() {
  return (
    <div className="flex items-center justify-center h-screen bg-[#0f0f0f]">
      <div className="flex gap-2">
        <span className="w-2 h-2 rounded-full bg-indigo-500 animate-bounce [animation-delay:-0.3s]" />
        <span className="w-2 h-2 rounded-full bg-indigo-500 animate-bounce [animation-delay:-0.15s]" />
        <span className="w-2 h-2 rounded-full bg-indigo-500 animate-bounce" />
      </div>
    </div>
  );
}
