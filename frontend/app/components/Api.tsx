import Axios, { AxiosInstance } from "axios";
import {
  ChatDetailType,
  ChatFormType,
  ChatType,
  DashboardDataType,
  PlanType,
  ResourceDataTypeWithPagination,
  ResourceType,
  ResourceFormType,
  ThemeType,
  UserMessageDataWithPagination,
  UserType,
  HandoffType,
  SessionMessageType,
  WorkspaceType,
  InviteType,
  MemberType,
  StaffAccess,
} from "../types/types";
import { pageWorkspace } from "./workspace";

const BASE_URL = `${process.env.NEXT_PUBLIC_BACKEND_PROTOCOL}://${process.env.NEXT_PUBLIC_BACKEND_DOMAIN}`;

export const api = Axios.create({
  baseURL: `${BASE_URL}/api/v1/`,
});

class Api {
  private token: string;
  private axios: AxiosInstance;

  constructor(token: string, workspace = pageWorkspace) {
    this.token = token;
    this.axios = Axios.create({
      baseURL: `${BASE_URL}/api/v1/`,
      headers: {
        Authorization: "Bearer " + this.token,
        ...(workspace && { "X-Workspace": workspace }),
      },
    });
  }

  async get_user_info() {
    const { data } = await this.axios.get<UserType>("user/me");
    return data;
  }

  async rename_workspace(name: string) {
    const { data } = await this.axios.patch<WorkspaceType>("workspace", {
      name,
    });
    return data;
  }

  async get_members() {
    const { data } = await this.axios.get<MemberType[]>("workspace/members/");
    return data;
  }

  async update_member(id: number, access: Partial<StaffAccess>) {
    await this.axios.patch(`workspace/members/${id}/`, access);
  }

  async remove_member(id: number) {
    await this.axios.delete(`workspace/members/${id}/`);
  }

  async get_invites() {
    const { data } = await this.axios.get<InviteType[]>("workspace/invites/");
    return data;
  }

  async create_invite(email: string, access: StaffAccess) {
    const { data } = await this.axios.post<InviteType>("workspace/invites/", {
      email,
      ...access,
    });
    return data;
  }

  async cancel_invite(identifier: string) {
    await this.axios.delete(`workspace/invites/${identifier}/`);
  }

  async accept_invite(identifier: string) {
    const { data } = await this.axios.post<WorkspaceType>(
      `invites/${identifier}`
    );
    return data;
  }

  async get_chatbots() {
    const { data } = await this.axios.get<ChatType[]>("rag/chats");
    return data;
  }
  async get_chatbot(slug: string) {
    const { data } = await this.axios.get<ChatDetailType>(`rag/chats/${slug}`);
    return data;
  }
  async create_chatbot(chatForm: ChatFormType) {
    const { data } = await this.axios.post<ChatFormType>("rag/chat/", chatForm);
    return data;
  }
  async get_messages(page?: string, query_params?: Record<string, string>) {
    const url = page
      ? page.replace(`${BASE_URL}/api/v1/`, "")
      : `rag/messages/`;
    const { data } = await this.axios.get<UserMessageDataWithPagination>(url, {
      params: query_params,
    });
    return data;
  }

  async send_agent_reply(
    bot_slug: string,
    session_id: string,
    message: string
  ) {
    const { data } = await this.axios.post<SessionMessageType>(
      `rag/${bot_slug}/${session_id}/handoff/reply/`,
      { message }
    );
    return data;
  }
  async send_human_handoff(
    bot_slug: string,
    session_id: string,
    req_data: HandoffType
  ) {
    const { data } = await this.axios.post<HandoffType>(
      `rag/${bot_slug}/${session_id}/handoff/`,
      req_data
    );

    return data;
  }

  async update_chatbot(
    slug: string,
    chatForm: ChatFormType,
    prev: ChatFormType
  ) {
    const req_data: any = {};
    Object.keys(chatForm).forEach((key) => {
      // @ts-ignore
      if (chatForm[key] !== prev[key]) {
        // @ts-ignore
        req_data[key] = chatForm[key];
      }
    });
    const { data } = await this.axios.patch<ChatFormType>(
      `rag/chat/${slug}/`,
      req_data
    );
    return data;
  }
  async get_preferences() {
    const { data } = await this.axios.get<ThemeType[]>(
      "rag/widget/preferences/"
    );

    return data;
  }

  async set_preference(chat_slug: string, identifier: string) {
    const { data } = await this.axios.post<ThemeType[]>(
      `rag/chat/${chat_slug}/preference/${identifier}/`
    );

    return data;
  }
  async create_resource(chat_slug: string, resource_form: ResourceFormType) {
    const form = new FormData();
    form.append("name", resource_form.name);
    form.append("document", resource_form.document);
    form.append("is_internal", String(!!resource_form.is_internal));

    const { data } = await this.axios.post<ResourceType>(
      `rag/${chat_slug}/resource/`,
      form
    );

    return data;
  }
  async get_resources(chat_slug: string) {
    const { data } = await this.axios.get<ResourceDataTypeWithPagination>(
      `rag/${chat_slug}/resource/`
    );
    return data;
  }

  async update_resource(
    chat_slug: string,
    resource_slug: string,
    resource_form: Partial<ResourceFormType>
  ) {
    const { document, ...fields } = resource_form;
    const { data } = await this.axios.patchForm<ResourceFormType>(
      `rag/${chat_slug}/resource/${resource_slug}/`,
      document ? { ...fields, document } : fields
    );
    return data;
  }

  async remove_resource(chat_slug: string, resource_slug: string) {
    const { data } = await this.axios.delete<ResourceFormType>(
      `rag/${chat_slug}/resource/${resource_slug}/`
    );
    return data;
  }

  async build_chatbot(chat_slug: string) {
    await this.axios.get(`rag/chat/${chat_slug}/build`);
  }

  async get_dashboard() {
    const { data } = await this.axios.get<DashboardDataType>("rag/dashboard/");

    return data;
  }

  async get_plan(id: string) {
    const { data } = await api.get<PlanType>(`plans/${id}/`);

    return data;
  }
}

export default Api;
