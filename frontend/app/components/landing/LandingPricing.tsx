import React from "react";
import { cn } from "@/lib/utils";
import { api } from "../Api";
import { PlanType } from "../../types/types";
import Button from "../brand/Button";

const number = (n: number) => new Intl.NumberFormat("en-US").format(n);

async function monthlyPlans(): Promise<PlanType[]> {
  try {
    const { data } = await api.get<PlanType[] | { results: PlanType[] }>("plans/", {
      params: { period: "monthly" },
    });
    return Array.isArray(data) ? data : data.results ?? [];
  } catch {
    return [];
  }
}

// Plans come from the backend (cheapest first); the most expensive one carries the Highland outline.
// Without plans, e.g. the API is down, the section is left out rather than shown empty.
export default async function LandingPricing() {
  const plans = await monthlyPlans();
  if (plans.length === 0) return null;
  const top = plans.length - 1;

  return (
    <section
      id="pricing"
      aria-labelledby="pricing-title"
      className="mx-auto max-w-[60rem] py-16 sm:py-24 lg:py-32"
    >
      <h2
        id="pricing-title"
        className="reveal text-balance text-center text-4xl font-extrabold leading-[1.05] tracking-[-0.03em] lg:text-5xl"
      >
        Start free, upgrade when it’s busy
      </h2>
      <ul className="mt-12 grid grid-cols-1 gap-5 md:grid-cols-2 lg:mt-16">
        {plans.map((plan, i) => {
          const free = Number(plan.price) === 0;
          return (
            <li
              key={plan.identifier}
              className={cn(
                "reveal flex flex-col gap-5 rounded-[1.25rem] border-[1.5px] border-adey-mist p-8",
                i === top && plans.length > 1 && "border-2 border-adey-highland"
              )}
            >
              <h3 className="text-[1.375rem] font-bold">{plan.name}</h3>
              <p className="text-5xl font-extrabold tracking-[-0.02em]">
                ${number(Number(plan.price))}
                <span className="text-base font-medium tracking-normal text-adey-seed/80"> / month</span>
              </p>
              <ul className="space-y-2.5">
                <li>
                  {number(plan.max_chatbot)} {plan.max_chatbot === 1 ? "assistant" : "assistants"}
                </li>
                <li>{number(plan.max_request_per_month)} messages a month</li>
                <li>
                  {number(plan.max_webapp_per_bot)} {plan.max_webapp_per_bot === 1 ? "website" : "websites"} per
                  assistant
                </li>
              </ul>
              <Button
                href={free ? "/auth/signup" : `/subscription/${plan.identifier}`}
                variant={free ? "secondary" : "primary"}
                className="mt-auto"
              >
                {free ? "Start free" : `Choose ${plan.name}`}
              </Button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
