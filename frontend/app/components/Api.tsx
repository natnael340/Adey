import Axios, { AxiosInstance } from "axios";
import {
  ChatDetailType,
  ChatFormType,
  ChatType,
  DashboardDataType,
  PlanType,
  ResourceType,
  ResourceFormType,
  ThemeType,
  UserMessageDataWithPagination,
  UserType,
  HandoffType,
  SessionMessageType,
  WorkspaceType,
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
  async create_resource(
    chat_slug: string,
    resource_form: ResourceFormType,
    onProgress: (percent: number) => void
  ) {
    const form = new FormData();
    form.append("name", resource_form.name);
    form.append("document", resource_form.document);
    form.append("is_internal", String(!!resource_form.is_internal));

    const { data } = await this.axios.post<ResourceType>(
      `rag/${chat_slug}/resource/`,
      form,
      { onUploadProgress: (e) => onProgress(Math.round((e.progress ?? 0) * 100)) }
    );

    return data;
  }
  async update_resource(
    chat_slug: string,
    resource_slug: string,
    resource_form: Partial<ResourceFormType>,
    onProgress?: (percent: number) => void
  ) {
    const { document, ...fields } = resource_form;
    const { data } = await this.axios.patchForm<ResourceType>(
      `rag/${chat_slug}/resource/${resource_slug}/`,
      document ? { ...fields, document } : fields,
      { onUploadProgress: (e) => onProgress?.(Math.round((e.progress ?? 0) * 100)) }
    );
    return data;
  }

  async build_resource(chat_slug: string, resource_slug: string) {
    await this.axios.post(`rag/${chat_slug}/resource/${resource_slug}/build/`);
  }

  async remove_resource(chat_slug: string, resource_slug: string) {
    const { data } = await this.axios.delete<ResourceFormType>(
      `rag/${chat_slug}/resource/${resource_slug}/`
    );
    return data;
  }

  // only for an API from before documents were built in the background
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
