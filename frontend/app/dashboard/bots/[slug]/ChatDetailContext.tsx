"use client";

import Api from "@/app/components/Api";
import { ChatDetailType, PreferenceType, ResourceType } from "@/app/types/types";
import React, {
  createContext,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

const POLL_MS = 2000;

export const Context = createContext<{
  botChanged: boolean;
  setBotChanged: (value: boolean) => void;
  api?: Api;
  formOpen: boolean;
  toggleFormOpen: () => void;
  allowedUrls: string[];
  setAllowedUrls: (value: string[]) => void;
  identifier: string;
  bot: ChatDetailType;
  setBot: (value: ChatDetailType) => void;
  preference: PreferenceType | null;
  setPreference: (value: PreferenceType | null) => void;
  resources: ResourceType[];
  refreshResources: () => Promise<void>;
}>({
  botChanged: false,
  setBotChanged: (value) => {},
  formOpen: false,
  toggleFormOpen: () => {},
  allowedUrls: [],
  setAllowedUrls: (value) => {},
  identifier: "",
  // @ts-ignore
  bot: null,
  setBot: (value) => {},
  preference: null,
  setPreference: (value) => {},
  resources: [],
  refreshResources: async () => {},
});

type ParamType = {
  children: React.ReactElement | React.ReactElement[];
  token: string;
  identifier: string;
  bot: ChatDetailType;
};
const ChatDetailContext = ({
  children,
  token,
  identifier,
  bot: _bot,
}: ParamType) => {
  const [botChanged, setBotChanged] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [allowedUrls, setAllowedUrls] = useState<string[]>([]);
  const [bot, setBot] = useState<ChatDetailType>(_bot);
  const [preference, setPreference] = useState<PreferenceType | null>(
    bot.preference?.preferences || null
  );
  // apart from bot, because every new bot object resets the edit form
  const [resources, setResources] = useState<ResourceType[]>(_bot.resources);
  const api = useMemo(() => new Api(token), [token]);

  const lastRefresh = useRef(0);
  const refreshResources = useCallback(async () => {
    const refresh = ++lastRefresh.current;
    const data = await api.get_chatbot(identifier);
    // a slow older answer must not replace a newer one
    if (refresh === lastRefresh.current) setResources(data.resources);
  }, [api, identifier]);

  const isBuilding = resources.some(
    (r) =>
      !r.is_internal &&
      (r.build_status === "waiting" || r.build_status === "building")
  );
  useEffect(() => {
    if (!isBuilding) return;
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    const poll = async () => {
      await refreshResources().catch(() => {});
      if (!stopped) timer = setTimeout(poll, POLL_MS);
    };
    timer = setTimeout(poll, POLL_MS);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [isBuilding, refreshResources]);

  const toggleFormOpen = () => {
    setFormOpen(!formOpen);
  };

  return (
    <Context.Provider
      value={{
        botChanged,
        setBotChanged,
        api: api,
        formOpen,
        toggleFormOpen,
        allowedUrls,
        setAllowedUrls,
        identifier,
        bot,
        setBot,
        preference,
        setPreference,
        resources,
        refreshResources,
      }}
    >
      {children}
    </Context.Provider>
  );
};

export default ChatDetailContext;
