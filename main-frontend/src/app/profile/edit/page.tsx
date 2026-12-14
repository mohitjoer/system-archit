import { redirect } from "next/navigation";
import { backendFetch } from "@/lib/backend";
import EditProfileForm from "./EditProfileForm";

export const dynamic = "force-dynamic";

export default async function EditProfilePage() {
  const res = await backendFetch("/api/user/me");
  if (res.status === 401) redirect("/sign-in?redirect=/profile/edit");
  if (res.status === 404) redirect("/onboarding");

  const { data: user } = await res.json();

  return (
    <EditProfileForm
      initialRole={user.role === 'client' ? 'client' : 'freelancer'}
      initialForm={{
        bio: user.bio || "",
        firstName: user.firstName || "",
        lastName: user.lastName || "",
        skills: user.skills?.join(", ") || "",
        portfolio: user.portfolio ?? [],
        experienceLevel: user.experienceLevel || "",
        companyName: user.companyName || "",
        companyWebsite: user.companyWebsite || "",
      }}
    />
  );
}
