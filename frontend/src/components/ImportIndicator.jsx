import { Link } from "react-router-dom";
import { Loader2 } from "lucide-react";
import { useImportQueue } from "@/lib/importQueueStore";

export const ImportIndicator = () => {
  const { queue, pauseSecondsLeft } = useImportQueue();
  const pending = queue.filter((it) => it.status !== "done" && it.status !== "error").length;
  if (pending === 0) return <span className="flex-1" />;
  const total = queue.length;
  return (
    <Link
      to="/import"
      data-testid="import-running-indicator"
      className="ml-auto mr-4 flex items-center gap-2 rounded-full border border-border px-3 py-1 text-xs text-muted-foreground transition-colors hover:border-primary/60 hover:text-foreground"
    >
      <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />
      <span>
        Importação em andamento · {total - pending}/{total} arquivos
        {pauseSecondsLeft ? ` · próximo em ${pauseSecondsLeft}s` : ""}
      </span>
    </Link>
  );
};
