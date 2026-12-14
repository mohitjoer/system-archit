import { notFound, redirect } from "next/navigation";
import { backendFetch } from "@/lib/backend";
import { getUserId } from "@/lib/session";
import JobDetails from "./JobDetails";

export const dynamic = "force-dynamic";

export default async function JobPage({ params }: { params: Promise<{ jobId: string }> }) {
  const { jobId } = await params;
  const [res, userId] = await Promise.all([
    backendFetch(`/api/job/${jobId}/detail`),
    getUserId(),
  ]);

  if (res.status === 401 || !userId) redirect(`/sign-in?redirect=/jobs/${jobId}`);
  if (!res.ok) notFound();

  const data = await res.json();

  return (
    <JobDetails
      job={data.job}
      currentUserId={userId}
      initialProposal={data.myProposal}
      initialProposals={data.proposals ?? undefined}
    />
  );
}
