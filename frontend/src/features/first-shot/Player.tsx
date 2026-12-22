import { useEffect, useRef, useState } from "react";
import { post, type Shot } from "./setup";


const paths = {
  film: "M3 5h18v14H3zM7 5v14m10-14v14M3 10h4m10 0h4M3 14h4m10 0h4",
  camera: "M2 6h13v12H2zM15 10l7-4v12l-7-4",
  image: "M3 4h18v16H3zM3 17l6-6 5 5 3-3 4 4M15 9h.5",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3",
  drive: "M2 13l4-9h12l4 9v6H2zM2 13h20m-5 3h1m-5 0h.2",
  chip: "M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",

  save: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  play: "M6 4l13 8-13 8z",
  pause: "M8 4v16m8-16v16",
  check: "M3 13l6 6L21 5",
};

export function Icon({ name }: { name: keyof typeof paths }) {
  return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={paths[name]} />
  </svg>;
}

type Props = { clips: Shot[]; onPlayed: (id: string) => void };

export function Player({ clips, onPlayed }: Props) {
  const [index, setIndex] = useState(clips.length - 1);
  const [fallback, setFallback] = useState(false);
  const [broken, setBroken] = useState(false);
  const video = useRef<HTMLVideoElement>(null);
  const sequence = useRef(false);
  const recorded = useRef(new Set<string>());
  const clip = clips[index];

  function play() {
    const player = video.current;
    if (!player) return;
    player.muted = false;
    player.currentTime = 0;
    setFallback(false);
    player.play()?.catch(error => {
      if (error.name !== "AbortError") setFallback(true);
    });
  }

  useEffect(() => {
    setBroken(false);
    play();
  }, [clip.id]);

  function select(i: number, both = false) {
    sequence.current = both;
    if (index === i) play();
    else setIndex(i);
  }

  function playing() {
    setFallback(false);
    onPlayed(clip.id);
    if (recorded.current.has(clip.id)) return;
    recorded.current.add(clip.id);
    void post("played", { id: clip.id }).catch(() => recorded.current.delete(clip.id));
  }

  return <>
    <div className="fs-film">
      <video data-testid="shot-player" controls playsInline ref={video} src={clip.url!} onPlaying={playing}
        onError={() => setBroken(true)}
        onEnded={() => {
          if (sequence.current && index + 1 < clips.length) select(index + 1, true);
          else sequence.current = false;
        }} />
      {broken ? <a className="fs-overlay" href={clip.url!} target="_blank" rel="noreferrer">
        Saved. Open video file
      </a> : fallback && <button className="fs-overlay" onClick={play}><Icon name="play" />Play</button>}
    </div>
    <div className="fs-caption">
      {broken && <button onClick={() => onPlayed(clip.id)}>Continue without playback</button>}
      {clips.map((item, i) => <button key={item.id} aria-pressed={index === i} onClick={() => select(i)}>
        <Icon name="play" />{clips.length === 1 ? "Replay" : "Shot " + (i + 1)}
      </button>)}
      <a href={clip.url!} download={"shot-" + (index + 1) + ".mp4"}><Icon name="save" />Save MP4</a>
    </div>
    {clips.length > 1 && <button className="fs-primary fs-both" onClick={() => select(0, true)}>
      <Icon name="film" />Play both with sound
    </button>}
  </>;
}
