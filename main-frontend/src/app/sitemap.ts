import type { MetadataRoute } from "next";
import { BACKEND_URL } from "@/lib/backend";

export const revalidate = 60;

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const baseUrl = "https://freelancebase.com";

  const staticRoutes: MetadataRoute.Sitemap = [
    {
      url: baseUrl,
      lastModified: new Date(),
      changeFrequency: "daily",
      priority: 1.0,
    },
    {
      url: `${baseUrl}/privacy`,
      lastModified: new Date("2026-05-18"),
      changeFrequency: "monthly",
      priority: 0.3,
    },
    {
      url: `${baseUrl}/terms`,
      lastModified: new Date(),
      changeFrequency: "monthly",
      priority: 0.3,
    },
    {
      url: `${baseUrl}/jobs/open`,
      lastModified: new Date(),
      changeFrequency: "daily",
      priority: 0.9,
    },
    {
      url: `${baseUrl}/sign-in`,
      lastModified: new Date(),
      changeFrequency: "yearly",
      priority: 0.5,
    },
    {
      url: `${baseUrl}/sign-up`,
      lastModified: new Date(),
      changeFrequency: "yearly",
      priority: 0.5,
    },
  ];

  try {
    // Public endpoint without cookies() so /sitemap.xml is static/ISR & Edge CDN-cacheable.
    const res = await fetch(`${BACKEND_URL}/api/sitemap-data`, {
      next: { revalidate: 60 },
    });
    if (!res.ok) throw new Error(`Sitemap data request failed (${res.status})`);

    const data = await res.json();
    const jobRoutes = (data.jobs ?? []).map((job: { jobId: string; updatedAt?: string }) => ({
      url: `${baseUrl}/jobs/${job.jobId}`,
      lastModified: job.updatedAt ? new Date(job.updatedAt) : new Date(),
      changeFrequency: "weekly" as const,
      priority: 0.8,
    }));

    const freelancerRoutes = (data.freelancers ?? []).map((user: { userId: string; updatedAt?: string }) => ({
      url: `${baseUrl}/profile/${user.userId}`,
      lastModified: user.updatedAt ? new Date(user.updatedAt) : new Date(),
      changeFrequency: "weekly" as const,
      priority: 0.7,
    }));

    return [...staticRoutes, ...jobRoutes, ...freelancerRoutes];
  } catch (error) {
    console.error("Failed to generate dynamic sitemap, returning static routes:", error);
    return staticRoutes;
  }
}
