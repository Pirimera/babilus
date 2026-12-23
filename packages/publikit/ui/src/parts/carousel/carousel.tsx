import {
  Children,
  createContext,
  useContext,
  useRef,
  useState,
  type ComponentProps,
  type MouseEvent,
  type ReactNode,
} from "react";
import {
  Carousel as CarouselPrimitive,
  CarouselContent as CarouselTrack,
  CarouselIndicator as CarouselIndicatorPrimitive,
  CarouselIndicatorGroup as CarouselIndicatorGroupPrimitive,
  CarouselItem as CarouselItemPrimitive,
  CarouselNext as CarouselNextPrimitive,
  CarouselPrevious as CarouselPreviousPrimitive,
  CarouselViewport,
  createCarouselController,
  type CarouselController,
} from "@ui-sdk/react/carousel";
import { ChevronLeft, ChevronRight } from "lucide-react";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";
import { Button } from "../button";

type ClassName = string | undefined;

const SlidePositionContext = createContext<{ index: number; count: number } | null>(null);

/** The page the carousel is on, so a counter can follow it without the caller wiring state. */
const CarouselPageContext = createContext<{ page: number; pageCount: number | null } | null>(null);

type CarouselProps = ComponentProps<typeof CarouselPrimitive> & {
  className?: ClassName;
  /**
   * Step a page when the pointer travels along the slides. Toward the next
   * page advances; a vertical carousel uses that axis. Off unless set.
   */
  hoverStep?: boolean;
};

const HOVER_STEP_THRESHOLD_PX = 30;
const HOVER_STEP_COOLDOWN_MS = 400;
const HOVER_STEP_CONTROL = "button, a, input, textarea, select, [role='slider'], [role='tab']";

function useHoverStep(
  enabled: boolean,
  orientation: "horizontal" | "vertical",
  controller: CarouselController,
) {
  const last = useRef<number | null>(null);
  const lastStepAt = useRef(0);

  const onMouseMove = (event: MouseEvent<HTMLDivElement>) => {
    if (!enabled) return;
    const vertical = orientation === "vertical";
    const position = vertical ? event.clientY : event.clientX;
    if (last.current === null) {
      last.current = position;
      return;
    }
    const delta = position - last.current;
    // A held button is a drag or a press. A control is its own target. Neither one should page.
    if (event.buttons !== 0 || (event.target instanceof Element && event.target.closest(HOVER_STEP_CONTROL))) {
      last.current = position;
      return;
    }
    const now = Date.now();
    if (Math.abs(delta) < HOVER_STEP_THRESHOLD_PX || now - lastStepAt.current < HOVER_STEP_COOLDOWN_MS) return;
    const rtl = !vertical && getComputedStyle(event.currentTarget).direction === "rtl";
    const towardNext = vertical ? delta > 0 : rtl ? delta < 0 : delta > 0;
    if (towardNext) controller.next();
    else controller.previous();
    lastStepAt.current = now;
    last.current = position;
  };

  const onMouseLeave = () => {
    last.current = null;
  };

  return { onMouseMove, onMouseLeave };
}

function Carousel({
  className,
  hoverStep = false,
  controller: controllerProp,
  orientation = "horizontal",
  onMouseMove,
  onMouseLeave,
  children,
  ...props
}: CarouselProps) {
  const [ownedController] = useState(createCarouselController);
  const controller = controllerProp ?? (hoverStep ? ownedController : undefined);
  const hover = useHoverStep(hoverStep, orientation, controller ?? ownedController);

  return (
    <CarouselPrimitive
      {...props}
      {...(controller ? { controller } : {})}
      orientation={orientation}
      className={cn("group/carousel relative", className)}
      onMouseMove={(event) => {
        onMouseMove?.(event);
        if (!event.defaultPrevented) hover.onMouseMove(event);
      }}
      onMouseLeave={(event) => {
        onMouseLeave?.(event);
        hover.onMouseLeave();
      }}
    >
      {(state) => (
        <CarouselPageContext.Provider value={{ page: state.page, pageCount: state.pageCount }}>
          {typeof children === "function" ? children(state) : children}
        </CarouselPageContext.Provider>
      )}
    </CarouselPrimitive>
  );
}

type CarouselContentProps = Omit<ComponentProps<typeof CarouselTrack>, "children"> & {
  className?: ClassName;
  viewportClassName?: string;
  children?: ReactNode;
};

/** Viewport plus the slide row. Slides learn their position here so their names are localized from the first render. */
function CarouselContent({ className, viewportClassName, children, ...props }: CarouselContentProps) {
  const slides = Children.toArray(children);
  return (
    <CarouselViewport
      className={cn("[scrollbar-width:none] [&::-webkit-scrollbar]:hidden", viewportClassName)}
    >
      <CarouselTrack className={className} {...props}>
        {slides.map((slide, index) => (
          <SlidePositionContext.Provider key={index} value={{ index, count: slides.length }}>
            {slide}
          </SlidePositionContext.Provider>
        ))}
      </CarouselTrack>
    </CarouselViewport>
  );
}

type CarouselItemProps = ComponentProps<typeof CarouselItemPrimitive> & { className?: ClassName };

function CarouselItem({ className, "aria-label": ariaLabel, ...props }: CarouselItemProps) {
  const position = useContext(SlidePositionContext);
  const { slidePosition } = useUiLabels();
  return (
    <CarouselItemPrimitive
      aria-label={ariaLabel ?? (position ? slidePosition(position.index + 1, position.count) : undefined)}
      className={cn("min-w-0 grow-0 basis-full", className)}
      {...props}
    />
  );
}

const stepClassName =
  "absolute z-10 touch-manipulation rounded-full data-[disabled]:hidden group-data-[orientation=vertical]/carousel:start-1/2 group-data-[orientation=vertical]/carousel:-translate-x-1/2 group-data-[orientation=vertical]/carousel:rotate-90 rtl:group-data-[orientation=vertical]/carousel:translate-x-1/2";

type CarouselStepProps = ComponentProps<typeof CarouselPreviousPrimitive> &
  Pick<ComponentProps<typeof Button>, "variant" | "size"> & { className?: ClassName };

function CarouselPrevious({
  "aria-label": ariaLabel,
  className,
  variant = "outline",
  size = "icon-sm",
  ...props
}: CarouselStepProps) {
  const { previousSlide } = useUiLabels();
  return (
    <CarouselPreviousPrimitive
      aria-label={ariaLabel ?? previousSlide}
      render={<Button variant={variant} size={size} />}
      className={cn(
        stepClassName,
        "inset-y-0 start-2 my-auto group-data-[orientation=vertical]/carousel:inset-y-auto group-data-[orientation=vertical]/carousel:top-2",
        className,
      )}
      {...props}
    >
      <ChevronLeft className="size-4 rtl:rotate-180" />
    </CarouselPreviousPrimitive>
  );
}

function CarouselNext({
  "aria-label": ariaLabel,
  className,
  variant = "outline",
  size = "icon-sm",
  ...props
}: CarouselStepProps) {
  const { nextSlide } = useUiLabels();
  return (
    <CarouselNextPrimitive
      aria-label={ariaLabel ?? nextSlide}
      render={<Button variant={variant} size={size} />}
      className={cn(
        stepClassName,
        "inset-y-0 end-2 my-auto group-data-[orientation=vertical]/carousel:inset-y-auto group-data-[orientation=vertical]/carousel:bottom-2",
        className,
      )}
      {...props}
    >
      <ChevronRight className="size-4 rtl:rotate-180" />
    </CarouselNextPrimitive>
  );
}

type CarouselCounterProps = {
  /** Page to show, from 1. Inside a carousel, the page it is on. */
  page?: number;
  /** How many pages to count. Inside a carousel, the measured page count. */
  count?: number;
  className?: ClassName;
};

/** "1 / 5" for the page the carousel is on. Hidden when there is only one page. */
function CarouselCounter({ page: pageProp, count: countProp, className }: CarouselCounterProps) {
  const state = useContext(CarouselPageContext);
  const { slidePosition } = useUiLabels();
  const page = pageProp ?? state?.page ?? 0;
  const count = countProp ?? state?.pageCount ?? 0;
  if (count < 2 || page < 1) return null;
  return (
    <div
      className={cn(
        "rounded-full bg-background/80 px-2 py-1 text-xs font-medium tabular-nums backdrop-blur-sm",
        className,
      )}
      aria-hidden
    >
      {slidePosition(page, count)}
    </div>
  );
}

type CarouselDotsProps = Omit<ComponentProps<typeof CarouselIndicatorGroupPrimitive>, "children"> & {
  /** How many pages to offer; dots past the measured page count hide themselves. */
  count: number;
  className?: ClassName;
  dotClassName?: string;
};

/**
 * Page indicators as a single-tab-stop tablist, one dot per page. Dots are drawn for the
 * page background; over images pass `dotClassName` with a media colour (e.g. `bg-white/60`).
 */
function CarouselDots({ count, className, dotClassName, ...props }: CarouselDotsProps) {
  const { goToSlide } = useUiLabels();
  return (
    <CarouselIndicatorGroupPrimitive className={cn("flex items-center gap-1.5", className)} {...props}>
      {Array.from({ length: count }, (_, index) => (
        <CarouselIndicatorPrimitive
          key={index}
          page={index + 1}
          aria-label={goToSlide(index + 1)}
          className={cn(
            "h-1.5 w-1.5 rounded-full bg-foreground/25 transition-[width,background-color] hover:bg-foreground/45 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring data-[selected]:w-6 data-[selected]:bg-primary",
            dotClassName,
          )}
        />
      ))}
    </CarouselIndicatorGroupPrimitive>
  );
}

export {
  Carousel,
  CarouselContent,
  CarouselItem,
  CarouselPrevious,
  CarouselNext,
  CarouselDots,
  CarouselCounter,
};
export type {
  CarouselProps,
  CarouselContentProps,
  CarouselItemProps,
  CarouselDotsProps,
  CarouselCounterProps,
};
