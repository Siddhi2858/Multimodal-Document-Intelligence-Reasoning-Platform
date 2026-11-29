import { useEffect, useRef, useState } from "react";
import mermaid from "mermaid";

mermaid.initialize({
  startOnLoad: false,
  theme: "dark",
  themeVariables: {
    darkMode: true,
    background: "#18181b",
    primaryColor: "#c8a84b",
    primaryTextColor: "#f4f4f5",
    primaryBorderColor: "#3f3f46",
    lineColor: "#71717a",
    secondaryColor: "#27272a",
    tertiaryColor: "#18181b",
  },
  securityLevel: "loose",
});

interface MermaidRendererProps {
  chart: string;
}

export function MermaidRenderer({ chart }: MermaidRendererProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [svg, setSvg] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let isMounted = true;
    if (!chart.trim()) return;

    const id = `mermaid-${Math.random().toString(36).substring(2, 9)}`;
    mermaid
      .render(id, chart)
      .then((result) => {
        if (isMounted) {
          setSvg(result.svg);
          setError(null);
        }
      })
      .catch((err) => {
        if (isMounted) {
          setError("Failed to render diagram");
          console.error("Mermaid error:", err);
        }
      });

    return () => {
      isMounted = false;
    };
  }, [chart]);

  if (error) {
    return (
      <div className="rounded border border-rule bg-night/80 p-4 text-xs text-muted">
        <p className="font-mono">{error}</p>
        <pre className="mt-2 max-h-40 overflow-x-auto text-[10px] text-muted/70">{chart}</pre>
      </div>
    );
  }

  return (
    <div
      ref={containerRef}
      className="flex justify-center overflow-x-auto p-4 [&>svg]:max-w-full"
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}
