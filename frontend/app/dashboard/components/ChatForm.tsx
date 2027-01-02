"use client";

import { ChatFormType } from "@/app/types/types";
import { motion } from "framer-motion";
import React from "react";
import { isAxiosError } from "axios";
import { Camera } from "lucide-react";
import { Textarea } from "@/components/ui/textarea";
import { useForm, Controller } from "react-hook-form";
import {
  DialogContent,
  DialogFooter,
  DialogHeader,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { DEFAULT_WIDGET_SETTINGS, WIDGET_LANGUAGES, WIDGET_POSITIONS } from "@/app/constants/consts";
import * as z from "zod";
import { zodResolver } from "@hookform/resolvers/zod";

type PropTypes = {
  chatForm: ChatFormType;
  toggleFormOpen: () => void;
  CreateChatBot: (data: ChatFormType) => void;
  edit?: boolean;
};

const ChatFormSchema = z.object({
  botName: z.string().trim().min(2, "Enter a name for your bot"),
  assistantName: z.string().trim().min(2, "Enter the assistant's name"),
  characters: z.string().optional(),
  role: z.string().optional(),
  businessName: z.string().trim().min(1, "Enter your business name"),
  urls: z.string().transform((value, ctx) => {
    const urls = new Set<string>();
    if (!value.trim()) return [];
    for (const entry of value.split(/,\s+|,(?=https?:\/\/)/i)) {
      const address = entry.trim();
      try {
        const url = new URL(address);
        if (!/^https?:\/\//i.test(address) || /\s/.test(address) || url.username || url.password) {
          throw new Error();
        }
        if (["/", "/*"].includes(url.pathname) && !url.search && !url.hash) {
          // The socket checks the origin and the live widget matches the full page URL.
          urls.add(url.origin + "/");
          urls.add(url.origin + "/*");
        } else {
          urls.add(address);
        }
      } catch {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: "Enter site addresses like https://example.com/ separated by commas.",
        });
        return z.NEVER;
      }
    }
    return Array.from(urls);
  }),
  description: z.string().trim().min(1, "Enter your business description"),
  avatar: z.string().optional(),
  greeting: z.string().trim().min(1, "Enter a greeting"),
  language: z.string(),
  position: z.string(),
  replyLanguages: z.array(z.string()),
  // react-hook-form registers a greeting field that was never shown as undefined
  greetings: z.record(z.string().optional()).optional().transform(
    (greetings) =>
      Object.fromEntries(
        Object.entries(greetings ?? {}).filter(([, text]) => text !== undefined)
      ) as Record<string, string>
  ),
});
type ChatFormValues = z.infer<typeof ChatFormSchema>;

const languageNames: Record<string, string> = WIDGET_LANGUAGES;

const ChatForm = ({
  chatForm,
  CreateChatBot,
  edit,
  toggleFormOpen,
}: PropTypes) => {
  const {
    register,
    handleSubmit,
    control,
    setValue,
    watch,
    getValues,
    setError,
    clearErrors,
    trigger,
    formState: { errors, isValid, isSubmitting },
  } = useForm<z.input<typeof ChatFormSchema>, unknown, ChatFormValues>({
    resolver: zodResolver(ChatFormSchema),
    mode: "onChange",
  });

  const defaultLanguage = watch("language", chatForm.widget_language);
  const replyLanguages = watch("replyLanguages", chatForm.reply_languages);
  const changeDefaultLanguage = (next: string) => {
    // each greeting stays with its language, and the old default stays allowed
    const standard = DEFAULT_WIDGET_SETTINGS.intro_text;
    const current = getValues("greeting");
    const translated = getValues(`greetings.${next}`) ?? chatForm.greetings[next];
    setValue(`greetings.${defaultLanguage}`, current === standard ? "" : current);
    setValue("greeting", translated?.trim() ? translated : standard, { shouldValidate: true });
    setValue("replyLanguages", Array.from(new Set([...replyLanguages, defaultLanguage, next])));
    setValue("language", next);
  };
  const urlError = errors.urls?.message ?? errors.root?.urls?.message;

  const onSubmit = async (data: ChatFormValues) => {
    try {
      await CreateChatBot({
        name: data.botName,
        assistant_name: data.assistantName,
        assistant_role: data.role ?? "",
        assistant_characters: data.characters
          ? data.characters.split(",").map((char) => char.trim())
          : [],
        business_name: data.businessName,
        allowed_urls: data.urls,
        business_description: data.description,
        assistant_picture_data: data.avatar ?? "",
        intro_text: data.greeting,
        widget_language: data.language,
        widget_position: data.position,
        reply_languages: data.replyLanguages,
        // keeps greetings of languages that are not ticked now
        greetings: { ...chatForm.greetings, ...data.greetings },
      });
    } catch (error) {
      const response = isAxiosError(error) ? error.response : undefined;
      if (response?.data?.allowed_urls) {
        setError("root.urls", {
          message: "Check each website address, including https:// and the domain.",
        });
        return;
      }
      setError("root", {
        message: response?.status === 403
          ? "You do not have permission to save this bot. Check your account."
          : response?.status === 400
            ? "Check your bot name, website addresses and image, then try again."
            : "Could not save your bot. Check your connection and try again.",
      });
    }
  };

  return (
    <DialogContent
      className="max-w-xl max-h-[90vh] p-0 overflow-y-auto"
      onOpenAutoFocus={() => {
        clearErrors("root");
        if (edit) void trigger();
      }}
    >
      <motion.div
        initial={{ opacity: 0, y: -20 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: 20 }}
        transition={{ duration: 0.3 }}
      >
        <DialogHeader className="bg-[#FEF8D6] text-black p-6">
          <h2 className="text-2xl font-semibold">
            {edit ? "Update" : "Create"} Your Chat Bot
          </h2>
          <p className="mt-1 text-sm opacity-80">
            Configure persona and business details
          </p>
        </DialogHeader>
        <form
          onSubmit={handleSubmit(onSubmit)}
          onChange={() => {
            if (!errors.root) return;
            clearErrors("root");
            void trigger(); // setError left isValid false, and the picture input does not recheck it
          }}
          className="p-6 space-y-5 bg-white"
        >
          <div className="flex items-center space-x-4">
            <Controller
              name="avatar"
              control={control}
              defaultValue={chatForm.assistant_picture_data ?? ""}
              render={({ field }) => (
                <Avatar
                  className="w-20 h-20 cursor-pointer"
                  onClick={() => document.getElementById("file-input")?.click()}
                >
                  {field.value ? (
                    <AvatarImage src={field.value} alt="Avatar" />
                  ) : (
                    <AvatarFallback className="flex items-center justify-center bg-[#FFFBEB] text-[#B89F5A]">
                      <Camera size={24} />
                    </AvatarFallback>
                  )}
                </Avatar>
              )}
            />
            <input
              id="file-input"
              type="file"
              accept="image/*"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (!file) return;
                const reader = new FileReader();
                reader.onload = () => {
                  setValue("avatar", reader.result as string);
                };
                reader.readAsDataURL(file);
              }}
            />
            <div className="flex-1">
              <Label htmlFor="botName">Bot Name (required)</Label>
              <Input
                id="botName"
                defaultValue={chatForm.name ?? ""}
                {...register("botName")}
                className="focus:border-[#F9E8A0]"
              />
              {errors.botName && (
                <p role="alert" className="text-sm text-red-700">
                  {errors.botName.message}
                </p>
              )}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <Label htmlFor="assistantName">Assistant Name (required)</Label>
              <Input
                id="assistantName"
                defaultValue={chatForm.assistant_name ?? ""}
                {...register("assistantName")}
                className="focus:border-[#F9E8A0]"
              />
              {errors.assistantName && (
                <p role="alert" className="text-sm text-red-700">
                  {errors.assistantName.message}
                </p>
              )}
            </div>
            <div>
              <Label htmlFor="role">Role</Label>
              <Input
                id="role"
                defaultValue={chatForm.assistant_role ?? ""}
                {...register("role")}
                className="focus:border-[#F9E8A0]"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <Label htmlFor="characters">Character Traits</Label>
              <Input
                id="characters"
                defaultValue={chatForm.assistant_characters?.join(", ") ?? ""}
                placeholder="e.g. friendly, witty"
                {...register("characters")}
                className="focus:border-[#F9E8A0]"
              />
            </div>
            <div>
              <Label htmlFor="businessName">Business Name (required)</Label>
              <Input
                id="businessName"
                defaultValue={chatForm.business_name ?? ""}
                {...register("businessName")}
                className="focus:border-[#F9E8A0]"
              />
              {errors.businessName && <p role="alert" className="text-sm text-red-700">{errors.businessName.message}</p>}
            </div>
          </div>

          <div>
            <Label htmlFor="urls">Allowed URLs</Label>
            <Input
              id="urls"
              defaultValue={chatForm.allowed_urls?.join(", ") ?? ""}
              placeholder="https://example.com/"
              {...register("urls")}
              className="focus:border-[#F9E8A0]"
            />
            {urlError && <p role="alert" className="text-sm text-red-700">{urlError}</p>}
          </div>

          <div>
            <Label htmlFor="description">Business Description (required)</Label>
            <Textarea
              id="description"
              defaultValue={chatForm.business_description ?? ""}
              rows={4}
              {...register("description")}
              className="focus:border-[#F9E8A0]"
            />
            {errors.description && <p role="alert" className="text-sm text-red-700">{errors.description.message}</p>}
          </div>

          <div className="grid grid-cols-2 gap-4">
            <Controller
              name="language"
              control={control}
              defaultValue={chatForm.widget_language}
              render={({ field }) => (
                <div>
                  <Label htmlFor="language">Default language</Label>
                  <Select value={field.value} onValueChange={changeDefaultLanguage}>
                    <SelectTrigger id="language">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {Object.entries(WIDGET_LANGUAGES).map(([value, label]) => (
                        <SelectItem key={value} value={value}>
                          {label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              )}
            />
            <Controller
              name="position"
              control={control}
              defaultValue={chatForm.widget_position}
              render={({ field }) => (
                <div>
                  <Label htmlFor="position">Widget Position</Label>
                  <Select value={field.value} onValueChange={field.onChange}>
                    <SelectTrigger id="position">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {Object.entries(WIDGET_POSITIONS).map(([value, label]) => (
                        <SelectItem key={value} value={value}>
                          {label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              )}
            />
          </div>

          <Controller
            name="replyLanguages"
            control={control}
            defaultValue={chatForm.reply_languages}
            render={({ field }) => (
              <fieldset>
                <legend className="text-sm font-medium">Languages Adey can reply in</legend>
                <div className="mt-2 flex flex-wrap gap-x-5 gap-y-2">
                  {Object.entries(WIDGET_LANGUAGES).map(([code, name]) => (
                    <div key={code} className="flex items-center gap-2">
                      <Checkbox
                        id={`reply-${code}`}
                        checked={code === defaultLanguage || field.value.includes(code)}
                        disabled={code === defaultLanguage}
                        onCheckedChange={(checked) =>
                          field.onChange(
                            checked === true
                              ? [...field.value, code]
                              : field.value.filter((value) => value !== code)
                          )
                        }
                      />
                      <Label htmlFor={`reply-${code}`}>{name}</Label>
                    </div>
                  ))}
                </div>
                <p className="mt-2 text-xs text-slate-500">
                  Visitors using any other language get the default language.
                </p>
              </fieldset>
            )}
          />

          <div>
            <Label htmlFor="greeting">Greeting ({languageNames[defaultLanguage]})</Label>
            <Textarea
              id="greeting"
              defaultValue={chatForm.intro_text}
              rows={2}
              {...register("greeting")}
              className="focus:border-[#F9E8A0]"
            />
            <p className="mt-1 text-xs text-slate-500">
              If you keep our standard greeting, each visitor sees it in their language.
            </p>
            {errors.greeting && (
              <p role="alert" className="text-sm text-red-700">
                {errors.greeting.message}
              </p>
            )}
          </div>

          {Object.entries(WIDGET_LANGUAGES)
            .filter(([code]) => code !== defaultLanguage && replyLanguages.includes(code))
            .map(([code, name]) => (
              <div key={code}>
                <Label htmlFor={`greeting-${code}`}>Greeting ({name})</Label>
                <Textarea
                  id={`greeting-${code}`}
                  defaultValue={chatForm.greetings[code] ?? ""}
                  rows={2}
                  dir="auto"
                  placeholder="Leave empty to use our standard greeting"
                  {...register(`greetings.${code}`)}
                  className="focus:border-[#F9E8A0]"
                />
              </div>
            ))}

          {errors.root?.message && <p role="alert" className="text-sm text-red-700">{errors.root.message}</p>}
          <DialogFooter className="flex justify-end space-x-3">
            <Button type="button" variant="secondary" onClick={toggleFormOpen}>
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={(!isValid && !errors.root) || isSubmitting}
              className="bg-[#F9E8A0] hover:bg-[#FEF8D6] text-black disabled:opacity-50"
            >
              {edit ? "Update" : "Create"} Bot
            </Button>
          </DialogFooter>
        </form>
      </motion.div>
    </DialogContent>
  );
};

export default ChatForm;
