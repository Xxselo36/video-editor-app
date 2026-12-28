import { useCurrentFrame } from "remotion";

export type ShotProps = {
  /** Frame within the shot, starting at 0. */
  readonly frame: number;
  /** Length of the shot in frames. */
  readonly duration: number;
};

export type Shot = {
  readonly id: string;
  /** First frame of the shot in the video. */
  readonly from: number;
  readonly component: React.FC<ShotProps>;
};

/**
 * Plays shots with hard cuts: shows the one that owns the current frame.
 * Goes inside `<Stage>`. Each shot is a component that returns the 3D
 * content of its scene, camera and light included.
 */
export const ShotPlayer: React.FC<{
  readonly shots: readonly Shot[];
  /** The frame after the last shot's last frame. */
  readonly end: number;
}> = ({ shots, end }) => {
  const frame = useCurrentFrame();
  let index = 0;
  for (let i = 0; i < shots.length; i++) {
    if (frame >= shots[i].from) index = i;
  }
  const shot = shots[index];
  const next = shots[index + 1]?.from ?? end;
  const Component = shot.component;

  return (
    <Component
      key={shot.id}
      frame={Math.max(0, frame - shot.from)}
      duration={next - shot.from}
    />
  );
};
