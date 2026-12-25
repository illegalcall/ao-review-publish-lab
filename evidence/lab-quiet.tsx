import "./lib/apply-initial-theme";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRouter, RouterProvider } from "@tanstack/react-router";
import { I18nextProvider } from "react-i18next";
import "./styles.css";
import { appI18n } from "./i18n";
import { useWorkspaceQuery } from "./hooks/useWorkspaceQuery";
import { BotSessionList } from "./components/bots/BotSessionList";
import { BotOpsProvider } from "./components/bots/bot-ops";
import { SessionLinkPreviewCard } from "./components/SessionLinkPreviewCard";
import { HoverCard, HoverCardTrigger } from "./components/ui/hover-card";
import { TooltipProvider } from "./components/ui/tooltip";

const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });

function Lab() {
	const sessions = useWorkspaceQuery({ includeCloud: false }).data?.find((project) => project.id === "lab")?.sessions;
	const silent = sessions?.find((session) => session.title === "Silent terminal");
	if (!silent) return null;
	return (
		<div className="flex h-screen gap-10 bg-background p-6 text-foreground">
			<section className="w-72">
				<p className="mb-2 text-xs text-muted-foreground">Session link preview</p>
				<HoverCard open>
					<HoverCardTrigger asChild><span className="text-sm">Silent terminal</span></HoverCardTrigger>
					<SessionLinkPreviewCard href={`ao://sessions/lab/${silent.id}`} side="bottom" align="start" />
				</HoverCard>
			</section>
			<section className="w-[440px]">
				<p className="mb-2 text-xs text-muted-foreground">Bot session list</p>
				<BotOpsProvider ops={{ sessions: { data: sessions, isLoading: false, failed: false } } as never}><BotSessionList onFilters={() => {}} /></BotOpsProvider>
			</section>
		</div>
	);
}
const router = createRouter({ routeTree: createRootRoute({ component: Lab }), history: createMemoryHistory() });
createRoot(document.getElementById("root")!).render(
	<I18nextProvider i18n={appI18n}><QueryClientProvider client={client}><TooltipProvider><RouterProvider router={router as never} /></TooltipProvider></QueryClientProvider></I18nextProvider>,
);
