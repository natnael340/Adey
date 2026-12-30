import type { Theme } from "./types";

export const DEFAULT_THEME: Theme = {
  chatBox: {
    headerBackgroundColor: "#EDD447",
    headerTitleColor: "#363636",
    headerSubTitleColor: "#4D4D4D",
    userChatColor: "#EDD447",
    assistantChatColor: "#E4E4E4",
    chatBackgroundColor: "#F8F9FC",
    userChatTextColor: "#363636",
    assistantChatTextColor: "#363636",
    inputBackgroundColor: "#FFFFFF",
    inputPlaceholderText: "Type your question",
    inputPlaceholderTextColor: "#6B6B6B",
    inputTextColor: "#363636",
    inputButtonColor: "#B45309",
  },
  widget: {
    widgetIconColor: "#363636",
    widgetBackgroundType: "gradient",
    widgetBackground: "linear-gradient(to bottom, #FFA751, #FFE259)",
  },
};

export const themeVars = ({ chatBox, widget }: Theme): Record<string, string> => ({
  "--header-bg": chatBox.headerBackgroundColor,
  "--header-title": chatBox.headerTitleColor,
  "--header-subtitle": chatBox.headerSubTitleColor,
  "--user-bg": chatBox.userChatColor,
  "--user-text": chatBox.userChatTextColor,
  "--assistant-bg": chatBox.assistantChatColor,
  "--assistant-text": chatBox.assistantChatTextColor,
  "--chat-bg": chatBox.chatBackgroundColor,
  "--input-bg": chatBox.inputBackgroundColor,
  "--input-text": chatBox.inputTextColor,
  "--input-placeholder": chatBox.inputPlaceholderTextColor,
  "--send": chatBox.inputButtonColor,
  "--launcher-bg": widget.widgetBackground,
  "--launcher-icon": widget.widgetIconColor,
});
