import { notFound, redirect } from "next/navigation";
import { backendFetch } from "@/lib/backend";
import JobForm from "@/app/jobs/JobForm";

export const dynamic = "force-dynamic";

export default async function EditJobPage({ params }: { params: Promise<{ jobId: string }> }) {
  const { jobId } = await params;
  const res = await backendFetch(`/api/job/edit/${jobId}`);
  if (res.status === 401) redirect(`/sign-in?redirect=/jobs/edit/${jobId}`);
  if (!res.ok) notFound();

  const data = await res.json();
  const job = data.data;

  return (
    <JobForm
      mode="edit"
      jobId={jobId}
      initial={{
        title: job.title,
        description: job.description,
        category: job.category,
        budget: String(job.budget),
        // Dropping these used to silently rewrite an hourly job as a fixed-price one.
        budgetType: job.budgetType === "hourly" ? "hourly" : "fixed",
        budgetMax: job.budgetMax ? String(job.budgetMax) : "",
        deadline: job.deadline?.toString() ?? "",
        references: job.references ?? [],
        resources: job.resources ?? [],
      }}
    />
  );
}
