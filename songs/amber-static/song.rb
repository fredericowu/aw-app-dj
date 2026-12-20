# Amber Static: Sonic Pi dialect, rendered offline (Ruby harness -> OSC score -> scsynth -N).
# 96 BPM, A minor, 24 bars (60 s). Original composition.
# Am | F | C | G, four bars each phrase. Hook: a 4-bar plucked melody that climbs from A to E and falls back
# (A C E D C | A C F E | G E D C | B D G A); it is the tune, doubled by a prophet lead in the drop.
use_bpm 96
use_random_seed 11

define :section do |bar|
  if bar < 4 then :intro
  elsif bar < 12 then :groove
  elsif bar < 16 then :break
  else :drop
  end
end

chords = ring(chord(:a3, :minor7), chord(:f3, :major7), chord(:c4, :major7), chord(:g3, :dom7))
roots = ring(:a1, :f1, :c2, :g1)

hook = [
  [[:a4, 1], [:c5, 0.5], [:e5, 1.5], [:d5, 0.5], [:c5, 0.5]],
  [[:a4, 1], [:c5, 1], [:f5, 1], [:e5, 1]],
  [[:g4, 0.5], [:e5, 1.5], [:d5, 1], [:c5, 1]],
  [[:b4, 1], [:d5, 1], [:g4, 1], [:a4, 1]]
]

live_loop :drums do
  bar = tick(:bar)
  s = section(bar)
  16.times do |i|
    if s == :groove || s == :drop
      sample :bd_haus, amp: 1.0 if [0, 6, 8, 11].include?(i)
      sample :sn_dub, amp: 0.7 if [4, 12].include?(i)
      sample :sn_dub, amp: 0.18 if one_in(9) && i.odd?
    end
    if s != :break
      sample :drum_cymbal_closed, amp: (i % 4 == 2 ? 0.5 : 0.22) * rrand(0.8, 1.0), pan: rrand(-0.3, 0.3)
    end
    sample :drum_cymbal_open, amp: 0.3 if s == :drop && i == 14
    sleep 0.25
  end
end

live_loop :bass do
  bar = tick(:bar)
  s = section(bar)
  root = note(roots[bar % 4])
  pat = ring(1, 0, 0, 1, 0, 0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 0)
  use_synth :tb303
  16.times do |i|
    if (s == :groove || s == :drop) && pat[i] == 1
      play root + (i == 11 ? 7 : 0), release: 0.2, cutoff: rrand(70, 95), res: 0.8, amp: 0.9
    end
    sleep 0.25
  end
end

live_loop :pad do
  bar = tick(:bar)
  s = section(bar)
  use_synth :hollow
  with_fx :reverb, room: 0.9, mix: 0.45 do
    play chords[bar % 4], attack: 0.5, release: 2.0, sustain: 0.0, cutoff: 80, amp: (s == :break ? 1.1 : 0.7)
    sleep 4
  end
end

live_loop :hook do
  ph = tick(:phrase)
  s = section(ph * 4)
  if s == :intro
    sleep 16
  else
    use_synth(s == :break ? :piano : :pluck)
    with_fx :echo, phase: 0.375, decay: 2, mix: 0.25 do
      hook.each do |bar|
        bar.each do |n, d|
          play n, release: d * 0.8, amp: (s == :break ? 1.2 : 0.8) * rrand(0.85, 1.0), pan: rrand(-0.25, 0.25)
          sleep d
        end
      end
    end
  end
end

live_loop :lead do
  ph = tick(:phrase)
  s = section(ph * 4)
  if s != :drop
    sleep 16
  else
    use_synth :prophet
    with_fx :reverb, room: 0.7, mix: 0.3 do
      hook.each do |bar|
        bar.each do |n, d|
          play note(n) + 12, release: d, cutoff: 95, amp: 0.35, res: 0.6
          sleep d
        end
      end
    end
  end
end
