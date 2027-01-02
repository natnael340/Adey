import { Session, User } from "next-auth";
import { JWT } from "next-auth/jwt";
import { ImageProps } from "next/image";

export type ChatType = {
  identifier: string;
  name: string;
  slug: string;
  assistant_name: string;
  assistant_role: string;
  business_description: string;
  business_name: string;
  assistant_characters: {
    name: string;
  }[];
  assistant_picture_url: string;
  resources: number;
  conversations: number;
  allowed_urls: string[] | [];
  status: string;
};

export type WidgetSettingsType = {
  intro_text: string;
  widget_language: string;
  widget_position: string;
};

export type ChatDetailType = {
  identifier: string;
  name: string;
  slug: string;
  assistant_name: string;
  assistant_role: string;
  business_description: string;
  business_name: string;
  assistant_characters: {
    name: string;
  }[];
  assistant_picture_url: string;
  resources: ResourceType[] | [];
  allowed_urls: string[] | [];
  status: string;
  preference: ThemeType | null;
} & WidgetSettingsType;

export type ChatFormType = {
  name: string;
  assistant_picture_data: string | null;
  assistant_name: string;
  assistant_characters: string[];
  assistant_role: string;
  business_name: string;
  business_description: string;
  allowed_urls: string[];
} & WidgetSettingsType;

export type ResourceFormType = {
  name: string;
  document: string | File;
  is_internal?: boolean;
};

export type ResourceType = {
  name: string;
  slug: string;
  document: string;
  document_type: string;
  is_internal: boolean;
  internal_hint: string;
};
export type ResourceDataTypeWithPagination = {
  count: number;
  next: null | string;
  prev: null | string;
  results: ResourceType[];
};

export type RegisterFormType = {
  email: string;
  password: string;
  confirm_password: string;
};

export interface AuthenticatedUser extends User {
  accessToken?: string;
  refreshToken?: string;
}

export type AuthenticationResponseType = {
  access: string;
  refresh: string;
};

export interface AuthenticatedUserToken extends JWT {
  accessToken?: string;
  refreshToken?: string;
}

export interface AuthenticatedUserSession extends Session {
  accessToken?: string;
}

export type ProfileType = {
  assistant_name: string;
  assistant_role: string;
  assistant_pic?: string;
};

export type MessageType = {
  message: string;
  message_type: string;
  sender?: string;
  seen: boolean;
};

export type UserMessageType = {
  username: string;
  message: string;
  message_type: string;
  session_id: string;
  created: string;
  chat: {
    name: string;
    slug: string;
    assistant_name?: string;
    assistant_picture_url?: string;
  };
  waiting: boolean;
};

export type UserMessageDataWithPagination = {
  count: number;
  next: null | string;
  prev: null | string;
  results: UserMessageType[];
};
export type DashboardMessageType = {
  date: string;
  count: number;
};

export type DashboardChatBotType = {
  name: string;
  message_count: number;
  message_data: DashboardMessageType[];
  user_session_count: number;
};

export type UserPlanType = {
  name: string;
  period: string;
  max_chatbot: number;
  max_webapp_per_bot: number;
  max_request_per_month: number;
  max_user_session: number;
  price: string;
};

export type DashboardDataType = {
  user_plan: UserPlanType;
  total_messages_count: number;
  total_chats_count: number;
  total_chat_bots_count: number;
  total_sessions_count: number;
  message_statistics: DashboardMessageType[];
  chat_statistics: DashboardChatBotType[];
};

export type GenericResponseType = {
  message: string;
  error: boolean;
};

export type PlanType = {
  identifier: string;
  name: string;
  period: string;
  max_chatbot: number;
  max_webapp_per_bot: number;
  max_request_per_month: number;
  max_user_session: number;
  price: number;
};

export type PreferenceType = {
  chatBox: {
    headerBackgroundColor: string;
    headerTitleColor: string;
    headerSubTitleColor: string;
    userChatColor: string;
    assistantChatColor: string;
    chatBackgroundColor: string;
    userChatTextColor: string;
    assistantChatTextColor: string;
    inputBackgroundColor: string;
    inputPlaceholderText: string;
    inputPlaceholderTextColor: string;
    inputTextColor: string;
    inputButtonColor: string;
  };
  widget: {
    widgetBackgroundType: "solid" | "gradient";
    widgetIconColor: string;
    widgetBackground: string;
  };
};

export type ThemeType = {
  identifier: string;
  name: string;
  preferences: PreferenceType;
};

export type AuthErrorMessage = {
  messages: string[];
  code?: string;
};

export type ResponseErrorType = {
  message: string;
  code: string;
};

export type UserType = {
  email: string;
  is_verified: boolean;
  // optional while a backend without workspaces can still answer
  workspaces?: WorkspaceType[];
  suggested_workspace_name?: string;
};

export type Access = "is_admin" | "can_chat" | "can_manage_bots";

export type StaffAccess = Record<Exclude<Access, "is_admin">, boolean>;

export type MemberType = {
  id: number;
  email: string;
  is_admin: boolean;
} & StaffAccess;

export type InviteType = {
  identifier: string;
  email: string;
  expires_at: string;
} & StaffAccess;

export type WorkspaceType = {
  identifier: string;
  name: string;
} & { [access in Access]?: boolean };

export type SessionMessageType = {
  id: number;
  message: string;
  message_type: "AI" | "HUMAN" | "AGENT" | "SYSTEM";
  created: string;
};

export type ConversationRef = {
  botSlug: string;
  sessionId: string;
};

export type HandoffType = {
  is_handoff: boolean;
};
