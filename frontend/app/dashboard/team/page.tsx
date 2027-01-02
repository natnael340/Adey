import { authApi, authToken, requireAccess } from "@/app/components/protected_api";
import Team from "./Team";

const TeamPage = async () => {
  await requireAccess("is_admin");
  const api = await authApi();
  const [members, invites] = await Promise.all([
    api.get_members(),
    api.get_invites(),
  ]);

  return (
    <Team
      initialMembers={members}
      initialInvites={invites}
      token={await authToken()}
    />
  );
};

export default TeamPage;
