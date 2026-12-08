import Link from "next/link";
import TrendForm from "@/components/TrendForm";
import ChatbotWidget from "@/components/ChatbotWidget";

export default function WorkbenchPage() {
  return (
    <main>
      <header>
        <Link className="back-link" href="/">← Earth Trends</Link>
        <h1>Earth Trend Detective</h1>
        <p>Explore NASA precipitation (IMERG) and temperature (MERRA-2) for Mexico: select regions on a map, compare places and periods, and see where heat and drought go together. Trends are exploratory, not climate-change attribution.</p>
      </header>
      <TrendForm />
      <ChatbotWidget />
    </main>
  );
}
