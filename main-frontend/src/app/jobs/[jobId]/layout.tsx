import type { Metadata } from "next";
import { backendFetch } from "@/lib/backend";

type Props = {
  children: React.ReactNode;
  params: Promise<{ jobId: string }>;
};

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { jobId } = await params;

  try {
    const res = await backendFetch(`/api/job/${jobId}/meta`);
    if (res.status === 404) {
      return {
        title: "Job Not Found",
        description: "The requested job listing could not be found.",
      };
    }
    if (!res.ok) throw new Error(`Job metadata request failed (${res.status})`);

    const job = await res.json();
    if (!job?.title) {
      return {
        title: "Job Not Found",
        description: "The requested job listing could not be found.",
      };
    }

    const trimmedDesc = job.description.length > 155 
      ? `${job.description.slice(0, 155)}...` 
      : job.description;

    return {
      title: `${job.title} ($${job.budget})`,
      description: trimmedDesc || `Apply to the ${job.title} job on FreelanceBase. Budget: $${job.budget}.`,
      openGraph: {
        title: `${job.title} - Apply on FreelanceBase`,
        description: trimmedDesc,
        type: "website",
      },
    };
  } catch (error) {
    console.error("Failed to generate metadata for job:", error);
    return {
      title: "Job Details",
      description: "View job details and apply on FreelanceBase.",
    };
  }
}

export default function JobDetailsLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
