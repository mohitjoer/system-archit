import { redirect } from "next/navigation";
import { backendFetch } from "@/lib/backend";
import ClientDashboard from "./ClientDashboard";
import FreelancerDashboard from "./FreelancerDashboard";

export const dynamic = "force-dynamic";

export default async function DashboardPage() {
  const res = await backendFetch("/api/dashboard");
  if (res.status === 401) redirect("/sign-in?redirect=/dashboard");
  if (res.status === 404) redirect("/onboarding");

  const data = await res.json();
  if (data.role === "client") {
    return <ClientDashboard client={data.client} jobs={data.jobs} />;
  }

  return <FreelancerDashboard freelancer={data.freelancer} proposals={data.proposals} />;
}
