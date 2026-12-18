import { ApiStatus } from "@/components/ApiStatus";
import { AskPanel } from "@/components/AskPanel";
import { CostBadge } from "@/components/CostBadge";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-6 px-4 py-8">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-2xl font-semibold">Text-to-SQL</h1>
        <div className="flex flex-wrap items-center gap-3">
          <CostBadge />
          <ApiStatus />
        </div>
      </header>
      <AskPanel />
    </main>
  );
}
