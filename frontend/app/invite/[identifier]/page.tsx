import { getServerSession } from "next-auth";
import { authOptions } from "@/pages/api/auth/[...nextauth]";
import AuthShell from "@/app/auth/components/AuthShell";
import {
  INVITE_GONE,
  apiFailure,
  inviteFailure,
} from "@/app/auth/components/utils";
import { api } from "@/app/components/Api";
import { currentUser } from "@/app/components/protected_api";
import { isInviteId } from "@/app/components/workspace";
import { AuthenticatedUserSession } from "@/app/types/types";
import InviteCard from "./InviteCard";

type PropType = { params: { identifier: string } };

const loadInvite = async (identifier: string) => {
  if (!isInviteId(identifier)) return { failure: INVITE_GONE };
  try {
    // without a token: an expired one would be refused, and this is public
    const { data } = await api.get<{ workspace: string }>(
      `invites/${identifier}`
    );
    return data;
  } catch (e) {
    return { failure: inviteFailure(e) };
  }
};

const Page = async ({ params: { identifier } }: PropType) => {
  const session = (await getServerSession(
    authOptions
  )) as AuthenticatedUserSession | null;
  const [invite, user] = await Promise.all([
    loadInvite(identifier),
    session && currentUser(),
  ]);

  // nobody can join before seeing which account it is
  const unknownAccount = session && !user ? apiFailure(null) : undefined;

  return (
    <AuthShell>
      <InviteCard
        identifier={identifier}
        failure={unknownAccount}
        {...invite}
        token={session?.accessToken}
        email={user?.email}
      />
    </AuthShell>
  );
};

export default Page;
