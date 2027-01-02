export type Sender = "AI" | "HUMAN" | "AGENT" | "SYSTEM";

export type Message = {
  message: string;
  sender: Sender;
  id?: number;
  client_id?: string;
  sources?: { title: string | null; page: number | null }[];
  status?: "sending" | "sent" | "failed";
  animate?: boolean;
};

/** Mirrors WIDGET_PREFERENCE_SCHEMA in adey_apps/rag/constants.py */
export type Theme = {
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

/** GET /api/v1/rag/chat_bot/<id>/ */
export type Settings = {
  session_id: string;
  assistant_name: string;
  assistant_pic: string;
  intro_text: string;
  language: string;
  /** Missing from backends released before per-visitor languages. */
  languages?: string[];
  greetings?: Record<string, string>;
  position: "left" | "right";
  preference: { preferences: Theme } | null;
  messages: Message[];
  unread_messages_count: number;
};

export type Frame = Partial<Message> & { type?: string; messages?: Message[] };
