import { cn } from "@/lib/utils";

/**
 * What the product does, in one picture: an answer, and the highlighted sentence it came from.
 * The texts are from the fictional demo documents.
 */
export function SourcePicture({ className }: { className?: string }) {
  return (
    <figure className={cn("w-full max-w-[34rem]", className)}>
      <div className="relative z-10 mr-6 rounded-xl bg-signal p-5 text-foreground shadow-[0_18px_40px_-12px_rgb(0_0_0/0.45)] sm:mr-12">
        <p className="font-display text-lg font-bold leading-snug sm:text-xl">How long does a full battery charge take?</p>
        <p className="mt-2 text-base leading-relaxed">A full battery charge takes 90 minutes.</p>
        <p className="mt-4 flex items-center gap-2.5 text-sm font-semibold">
          <span className="flex size-6 shrink-0 items-center justify-center rounded bg-frame text-xs font-bold text-mark">1</span>
          PickPal User Guide, page 2
        </p>
      </div>
      <div className="-mt-5 ml-0 rounded-b-xl bg-white px-[1.9rem] pb-8 text-[15px] leading-relaxed text-foreground">
        <div className="border-l-[3px] border-mark pb-4 pl-6 pt-12">
          <p className="font-display text-lg font-bold">Battery and charging</p>
          <p className="mt-2 text-muted-foreground">On one charge, the battery runs for 10 hours of normal operation.</p>
        </div>
        <p className="rounded-sm rounded-tl-none bg-mark px-3 py-2 font-medium sm:pl-6">A full battery charge takes 90 minutes.</p>
        <p className="mt-3 pl-6 text-muted-foreground">
          The robot returns to its charging dock on its own when the battery level falls below 15 percent.
        </p>
        <p className="mt-3 pl-6 text-muted-foreground max-sm:hidden">
          Use only the supplied charging dock. The dock needs 40 centimetres of free space on each side.
        </p>
      </div>
      <figcaption className="mt-3 text-[13px] text-frame-muted">
        Example from the demo workspace. The company and its documents are fictional.
      </figcaption>
    </figure>
  );
}
