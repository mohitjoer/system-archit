import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { backendFetch } from "@/lib/backend";
import ProfileView, { type IUser, type Project } from "./ProfileView";

type UserProfile = {
  user: IUser;
  projects: Project[];
};

async function getUserProfile(userid: string): Promise<UserProfile | null> {
  try {
    const res = await backendFetch(`/api/profile/${userid}`);
    if (!res.ok) return null;

    const data = await res.json();
    if (!data.user) return null;

    return {
      user: data.user as IUser,
      projects: (data.projects ?? []) as Project[],
    };
  } catch {
    return null;
  }
}

export async function generateMetadata({ params }: { params: Promise<{ userid: string }> }): Promise<Metadata> {
  const { userid } = await params;
  const profile = await getUserProfile(userid);
  if (!profile) {
    return {
      title: "Profile Not Found",
      description: "This FreelanceBase profile does not exist.",
    };
  }

  const { user } = profile;
  const fullName = `${user.firstName}${user.lastName ? ` ${user.lastName}` : ""}`;
  const roleStr = user.role.charAt(0).toUpperCase() + user.role.slice(1);
  const userBio = user.bio || `View the professional profile of ${fullName} (${roleStr}) on FreelanceBase.`;

  return {
    title: `${fullName} - ${roleStr} Profile`,
    description: userBio.slice(0, 160),
    openGraph: {
      title: `${fullName} - FreelanceBase Profile`,
      description: userBio.slice(0, 160),
      type: "profile",
      images: [user.userImage || "/default-avatar.png"],
    },
  };
}

export default async function PublicProfilePage({ params }: { params: Promise<{ userid: string }> }) {
  const { userid } = await params;
  const profile = await getUserProfile(userid);
  if (!profile) notFound();

  return <ProfileView user={profile.user} projects={profile.projects ?? []} />;
}
