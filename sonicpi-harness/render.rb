# Sonic Pi language harness: runs a song written in the Sonic Pi dialect on the real Ruby interpreter,
# in virtual time, and writes an OSC score for the offline scsynth stage (scsynth -N).
#
#   ruby --disable=gems render.rb SONG.rb OUT.osc SECONDS SEED SYNTHDEFS_DIR SAMPLES_DIR
#
# No threads, no sockets, no gems, no real clock: every `sleep` yields a Fiber and the scheduler advances
# a virtual clock, so the same source and seed always write the same bytes. The sounds are Sonic Pi's own
# compiled synth defs (sonic-pi-*.scsyndef) and its CC0 samples; only the language side is ours.
# It runs a documented subset of Sonic Pi. A word outside the subset stops the render with its name and line.
#
# The song runs inside bubblewrap (dj/sandbox.py); the checks below give clear errors and are not the boundary.

require "ripper"

class SongError < StandardError; end

LABEL = "song.rb"
MIXBUS = 16                # the top-level synth bus (stereo); fx buses follow in pairs
FIRST_FX_BUS = 18
MAX_AUDIO_BUS = 1000       # scsynth default is 1024 audio buses
MAX_VOICES = 800           # scsynth default is 1024 nodes; groups, mixer and fx sit beside the voices
MAX_EVENTS = 400_000
FADE_S = 3.0
END_TAIL_S = 0.5
KILL_DELAY = 1.0

ALLOWED_CONSTS = %w[Math Float Integer Rational Array Hash String Symbol Range Numeric].freeze
DENIED_WORDS = %w[send __send__ public_send instance_eval instance_exec class_eval module_eval eval binding system exec
                  spawn fork open require require_relative load method methods instance_variable_get
                  instance_variable_set const_get define_method singleton_class exit exit! abort trap at_exit
                  syscall autoload gets readline readlines].freeze
DENIED_KW = %w[class module alias undef BEGIN END].freeze
NOT_SYNTH = %w[mixer recorder scope server-info amp_stereo_monitor basic_mixer live_audio live_audio_mono
               live_audio_stereo sound_in sound_in_stereo basic_mono_player basic_stereo_player mono_player
               stereo_player].freeze
NOT_FX = %w[fx_record fx_scope_out fx_sound_out fx_sound_out_stereo].freeze

# -- OSC ---------------------------------------------------------------------------------------------
module Osc
  def self.str(s)
    b = s.b + "\0".b
    b + "\0".b * ((-b.bytesize) % 4)
  end

  def self.msg(address, *args)
    tags = ",".b
    payload = "".b
    args.each do |v|
      case v
      when String
        if v.encoding == Encoding::BINARY && v.start_with?("SCgf")
          tags << "b"; payload << [v.bytesize].pack("N") << v << "\0".b * ((-v.bytesize) % 4)
        else
          tags << "s"; payload << str(v)
        end
      when Float, Rational
        tags << "f"; payload << [v.to_f].pack("g")
      when Integer
        tags << "i"; payload << [v].pack("N")
      else
        raise SongError, "internal: cannot encode #{v.class}"
      end
    end
    str(address) + str(tags) + payload
  end

  def self.bundle(t, m)
    t = t.to_f
    sec = t.floor
    frac = ((t - sec) * 4294967296).to_i
    frac = 1 if t == 0
    "#bundle\0".b + [sec, frac].pack("NN") + [m.bytesize].pack("N") + m
  end
end

# -- synth def and sample metadata --------------------------------------------------------------------
module Defs
  # parameter names (in order) of one compiled .scsyndef, SuperCollider "SCgf" versions 1 and 2
  def self.params(path)
    d = File.binread(path)
    o = 0
    rd = lambda do |n, fmt|
      raise SongError, "internal: short synth def #{File.basename(path)}" if o + n > d.bytesize
      v = d.byteslice(o, n).unpack1(fmt); o += n; v
    end
    raise SongError, "internal: not a synth def #{File.basename(path)}" unless d.byteslice(0, 4) == "SCgf"
    o = 4
    ver = rd.(4, "l>")
    rd.(2, "s>")                                  # number of defs
    ps = lambda { n = rd.(1, "C"); s = d.byteslice(o, n); o += n; s }
    ps.()
    cnt = ver == 1 ? [2, "s>"] : [4, "l>"]
    nc = rd.(*cnt); o += 4 * nc
    np = rd.(*cnt); o += 4 * np
    nn = rd.(*cnt)
    names = []
    nn.times { names << ps.(); rd.(*cnt) }
    names
  end
end

module Flac
  # [channels, frames, rate] from the STREAMINFO block
  def self.info(path)
    h = File.binread(path, 26)
    raise SongError, "internal: #{File.basename(path)} is not FLAC" unless h && h.byteslice(0, 4) == "fLaC"
    v = h.byteslice(18, 8).unpack1("Q>")
    [((v >> 41) & 7) + 1, v & ((1 << 36) - 1), v >> 44]
  end
end

# -- music theory ---------------------------------------------------------------------------------------
NOTE_BASE = { "c" => 0, "d" => 2, "e" => 4, "f" => 5, "g" => 7, "a" => 9, "b" => 11 }.freeze
SCALES = {
  major: [2, 2, 1, 2, 2, 2, 1], minor: [2, 1, 2, 2, 1, 2, 2], natural_minor: [2, 1, 2, 2, 1, 2, 2],
  aeolian: [2, 1, 2, 2, 1, 2, 2], ionian: [2, 2, 1, 2, 2, 2, 1], dorian: [2, 1, 2, 2, 2, 1, 2],
  phrygian: [1, 2, 2, 2, 1, 2, 2], lydian: [2, 2, 2, 1, 2, 2, 1], mixolydian: [2, 2, 1, 2, 2, 1, 2],
  locrian: [1, 2, 2, 1, 2, 2, 2], harmonic_minor: [2, 1, 2, 2, 1, 3, 1], melodic_minor: [2, 1, 2, 2, 2, 2, 1],
  major_pentatonic: [2, 2, 3, 2, 3], minor_pentatonic: [3, 2, 2, 3, 2], blues_minor: [3, 2, 1, 1, 3, 2],
  whole_tone: [2, 2, 2, 2, 2, 2], chromatic: [1] * 12
}.freeze
CHORDS = {
  major: [0, 4, 7], minor: [0, 3, 7], major7: [0, 4, 7, 11], minor7: [0, 3, 7, 10], dom7: [0, 4, 7, 10],
  "7": [0, 4, 7, 10], sus2: [0, 2, 7], sus4: [0, 5, 7], dim: [0, 3, 6], aug: [0, 4, 8], m: [0, 3, 7],
  add9: [0, 4, 7, 14], minor9: [0, 3, 7, 10, 14], major9: [0, 4, 7, 11, 14], m7: [0, 3, 7, 10],
  m9: [0, 3, 7, 10, 14], dim7: [0, 3, 6, 9], six: [0, 4, 7, 9], m6: [0, 3, 7, 9]
}.freeze

# An immutable-style Sonic Pi ring: indexes wrap around.
class Ring < Array
  def [](i, *rest)
    return super(i, *rest) unless rest.empty? && i.is_a?(Integer)
    return nil if empty?
    at(i % size)
  end

  def reverse; Ring.new(super); end
  def rotate(n = 1); Ring.new(super); end
  def mirror; Ring.new(self + reverse); end
  def reflect; Ring.new(self + reverse.drop(1)); end
  def take(n); Ring.new(Array.new(n) { |i| self[i] }); end
  def drop(n); Ring.new(super); end
  def ring; self; end
  def shuffle; Ring.new(super(random: Cur.ctx.rng)); end
end

# The thread the scheduler is running now, for the Array/Ring helpers (choose, tick, ...).
module Cur
  class << self; attr_accessor :ctx; end
end

class Array
  def ring; Ring.new(self); end
  def choose; empty? ? nil : self[Cur.ctx.rng.rand(size)]; end
  def pick(n = 1); Ring.new(Array.new(n.to_i) { choose }); end
  def tick(key = :__default)
    c = Cur.ctx
    c.ticks[key] += 1
    self[c.ticks[key]]
  end
  def look(key = :__default) = self[[Cur.ctx.ticks[key], 0].max]
end

class Ctx
  attr_accessor :t, :bpm, :synth, :defaults, :rng, :out_bus, :ticks, :transpose, :slept, :name
  def initialize(name, rng)
    @name = name; @t = Rational(0); @bpm = 60; @synth = :beep; @defaults = {}; @rng = rng
    @out_bus = MIXBUS; @ticks = Hash.new(-1); @transpose = 0; @slept = false
  end

  def fork(name, rng)
    c = Ctx.new(name, rng)
    c.t = @t; c.bpm = @bpm; c.synth = @synth; c.defaults = @defaults.dup; c.out_bus = @out_bus
    c.transpose = @transpose
    c
  end
end

class Node
  attr_reader :id, :def_name
  def initialize(id, def_name); @id = id; @def_name = def_name; end
end

# -- the interpreter (the song's `self`) -------------------------------------------------------------------
class Song < BasicObject
  # Internal code reaches the harness constants through Object; the song only gets what scan() let through.
  def self.const_missing(name) = ::Object.const_get(name)

  def initialize(seconds:, seed:, defs_dir:, samples_dir:)
    @end = ::Kernel.Rational(seconds)
    @seed = seed
    @defs_dir = defs_dir
    @samples_dir = samples_dir
    @events = []
    @seq = 0
    @next_node = 1000
    @def_cache = {}
    @used_defs = {}
    @sample_names = ::Dir.children(samples_dir).select { |f| f.end_with?(".flac") }.map { |f| f.sub(/\.flac\z/, "") }.sort
    @buffers = {}
    @bus_free_at = {}
    @voice_ends = []
    @heap = []
    @user_defs = {}
    @loop_names = {}
    @cur = nil
    @volume = 1.0
    @log_lines = 0
  end

  # ---- running -------------------------------------------------------------------------------------------
  def __run(source)
    ::Kernel.srand(@seed)
    main = Ctx.new("main", ::Random.new(@seed))
    __spawn(main) { instance_eval(source, LABEL, 1) }
    until @heap.empty?
      t, _s, fiber, ctx = @heap.shift
      break if t >= @end
      @cur = ctx
      Cur.ctx = ctx
      begin
        fiber.resume
        __schedule(ctx.t, fiber, ctx) if fiber.alive?
      rescue SongError, ::StandardError, ::ScriptError => e
        ::Kernel.raise SongError, __describe(e)
      end
    end
    @cur = nil
  end

  def __spawn(ctx, &body)
    f = ::Fiber.new do
      ::Kernel.catch(:sp_stop) { body.call }
      :done
    end
    __schedule(ctx.t, f, ctx)
  end

  def __schedule(t, fiber, ctx)
    @seq += 1
    entry = [t, @seq, fiber, ctx]
    i = @heap.bsearch_index { |e| (e[0] <=> t).nonzero? ? e[0] > t : e[1] > @seq } || @heap.size
    @heap.insert(i, entry)
  end

  def __describe(e)
    return e.message if e.is_a?(SongError) && e.message.include?("(line ")
    line = (e.backtrace_locations || []).find { |l| l.path == LABEL }&.lineno
    where = line ? " (line #{line})" : ""
    case e
    when SongError then "#{e.message}#{where}"
    when ::SyntaxError then "syntax error: #{e.message.lines.first.to_s.strip[0, 160]}"
    when ::NoMethodError, ::NameError then "#{e.class}: #{e.message.lines.first.to_s.strip[0, 160]}#{where}"
    else "#{e.class}: #{e.message.to_s.lines.first.to_s.strip[0, 160]}#{where}"
    end
  end

  def __line
    ::Kernel.caller_locations(2, 40).find { |l| l.path == LABEL }&.lineno
  end

  def __fail(msg)
    line = __line
    ::Kernel.raise SongError, line ? "#{msg} (line #{line})" : msg
  end

  def __ctx
    @cur || ::Kernel.raise(SongError, "internal: no running thread")
  end

  def __emit(t, prio, bytes)
    ::Kernel.raise SongError, "too many events (more than #{MAX_EVENTS})" if @events.size >= MAX_EVENTS
    @seq += 1
    @events << [t, prio, @seq, bytes]
  end

  def __send_osc(t, *args)
    __emit(t, 5, Osc.msg(*args))
  end

  # ---- unknown words -----------------------------------------------------------------------------------
  def method_missing(name, *args, &blk)
    d = @user_defs[name]
    return instance_exec(*args, &d) if d
    line = ::Kernel.caller_locations(1, 40).find { |l| l.path == LABEL }&.lineno
    ::Kernel.raise SongError, "unknown word '#{name}'#{line ? " (line #{line})" : ""}: not part of the sonicpi subset"
  end

  # ---- plain Ruby helpers the dialect needs ------------------------------------------------------------------
  def raise(*a) = ::Kernel.raise(*a)
  def lambda(&b) = ::Kernel.lambda(&b)
  def proc(&b) = ::Kernel.proc(&b)
  def format(*a) = ::Kernel.format(*a)
  def sprintf(*a) = ::Kernel.format(*a)
  def Integer(*a) = ::Kernel.Integer(*a)
  def Float(*a) = ::Kernel.Float(*a)
  def Rational(*a) = ::Kernel.Rational(*a)
  def Array(*a) = ::Kernel.Array(*a)
  def String(*a) = ::Kernel.String(*a)
  def freeze = self
  def inspect = "main"
  def to_s = "main"

  def puts(*a)
    @log_lines += 1
    ::Kernel.warn(a.map(&:to_s).join(" ")[0, 200]) if @log_lines <= 200
    nil
  end
  alias_method :print, :puts
  def p(*a) = puts(*a.map { |x| x.inspect })

  # ---- time -------------------------------------------------------------------------------------------------
  def sleep(beats)
    __fail "sleep needs a number" unless beats.is_a?(::Numeric)
    __fail "sleep cannot be negative" if beats < 0
    c = __ctx
    b = beats.is_a?(::Float) ? beats.rationalize(::Kernel.Rational(1, 100_000)) : ::Kernel.Rational(beats)
    c.t += b * 60 / c.bpm
    c.slept = true
    ::Fiber.yield
    nil
  end
  alias_method :wait, :sleep

  def use_bpm(n)
    __fail "use_bpm needs a positive number" unless n.is_a?(::Numeric) && n > 0
    __ctx.bpm = n.is_a?(::Float) ? n.rationalize(::Kernel.Rational(1, 1000)) : ::Kernel.Rational(n)
    nil
  end

  def with_bpm(n, &blk)
    __fail "with_bpm needs a block" unless blk
    c = __ctx
    old = c.bpm
    use_bpm(n)
    blk.call
  ensure
    c.bpm = old if c
  end

  def use_synth(name)
    __synth_def(name)
    __ctx.synth = name.to_sym
    nil
  end

  def with_synth(name, &blk)
    __fail "with_synth needs a block" unless blk
    c = __ctx
    old = c.synth
    use_synth(name)
    blk.call
  ensure
    c.synth = old if c
  end

  def use_synth_defaults(opts = {}, **kw)
    __ctx.defaults = opts.merge(kw)
    nil
  end

  def use_transpose(n)
    __ctx.transpose = n
    nil
  end

  def use_random_seed(n)
    __ctx.rng = ::Random.new(n.to_i)
    __ctx.ticks = ::Hash.new(-1)
    nil
  end

  def use_debug(*) = nil
  def use_arg_checks(*) = nil
  def use_bpm_mul(*) = __fail("use_bpm_mul is not part of the sonicpi subset")

  def set_volume!(v)
    __fail "set_volume! needs a number" unless v.is_a?(::Numeric)
    @volume = v.to_f
    nil
  end

  # ---- threads ----------------------------------------------------------------------------------------------
  def define(name, &blk)
    __fail "define needs a block" unless blk
    @user_defs[name.to_sym] = blk
    nil
  end

  def live_loop(name, opts = {}, **kw, &blk)
    __fail "live_loop needs a block" unless blk
    o = opts.merge(kw)
    bad = o.keys - [:delay]
    __fail "live_loop option #{bad.first.inspect} is not part of the sonicpi subset" unless bad.empty?
    nm = name.to_sym
    line = __line
    __fail "live_loop :#{nm} is defined twice" if @loop_names[nm]
    @loop_names[nm] = true
    c = __ctx.fork(nm, ::Random.new(@seed ^ __hash(nm.to_s)))
    c.t += ::Kernel.Rational(o[:delay]) * 60 / c.bpm if o[:delay]
    __spawn(c) do
      while true
        t0 = c.t
        blk.call
        unless c.t > t0
          ::Kernel.raise SongError, "live_loop :#{nm} runs without a sleep, so time never advances (line #{line})"
        end
      end
    end
    nil
  end

  def in_thread(opts = {}, **kw, &blk)
    __fail "in_thread needs a block" unless blk
    o = opts.merge(kw)
    bad = o.keys - [:name, :delay]
    __fail "in_thread option #{bad.first.inspect} is not part of the sonicpi subset" unless bad.empty?
    nm = (o[:name] || "thread#{@seq}").to_s
    c = __ctx.fork(nm, ::Random.new(@seed ^ __hash(nm)))
    c.t += ::Kernel.Rational(o[:delay]) * 60 / c.bpm if o[:delay]
    __spawn(c) { blk.call }
    nil
  end

  # `loop do ... end` inside a thread: repeats until the thread stops, and must sleep.
  def loop(&blk)
    c = __ctx
    line = __line
    while true
      t0 = c.t
      blk.call
      ::Kernel.raise SongError, "loop runs without a sleep, so time never advances (line #{line})" unless c.t > t0
    end
  end

  def stop
    ::Kernel.throw :sp_stop
  end

  def __hash(s)
    h = 2166136261
    s.each_byte { |b| h = ((h ^ b) * 16777619) & 0xffffffff }
    h
  end

  # ---- randomness and rings ----------------------------------------------------------------------------------
  def rand(max = 1) = __ctx.rng.rand * max
  def rrand(a, b) = a + __ctx.rng.rand * (b - a)
  def rand_i(max = 2) = __ctx.rng.rand(max.to_i)
  def rrand_i(a, b) = __ctx.rng.rand(a.to_i..b.to_i)
  def dice(n = 6) = __ctx.rng.rand(1..n.to_i)
  def one_in(n) = __ctx.rng.rand(n.to_i) == 0
  def choose(list) = list.to_a.choose
  def ring(*a) = Ring.new(a)
  def knit(*a) = Ring.new(a.each_slice(2).flat_map { |v, n| [v] * n })
  def range(a, b, step = 1) = Ring.new((a...b).step(step).to_a)
  def line(a, b, steps: 4) = Ring.new((0...steps).map { |i| a + (b - a) * i.to_f / steps })
  def shuffle(list) = list.to_a.shuffle(random: __ctx.rng)

  def spread(k, n)
    k = k.to_i; n = n.to_i
    __fail "spread needs 0 <= k <= n and n > 0" unless k >= 0 && n > 0 && k <= n
    return Ring.new(::Array.new(n, k > 0)) if k == 0 || k == n
    a = ::Array.new(k) { [true] }
    b = ::Array.new(n - k) { [false] }
    while b.size > 1
      m = [a.size, b.size].min
      merged = ::Array.new(m) { |i| a[i] + b[i] }
      rest = a.size > b.size ? a.drop(m) : b.drop(m)
      a, b = merged, rest
    end
    Ring.new((a + b).flatten)
  end

  def tick(key = :__default, step: 1)
    c = __ctx
    c.ticks[key] += 1
    c.ticks[key]
  end

  def look(key = :__default) = __ctx.ticks[key] < 0 ? 0 : __ctx.ticks[key]

  # ---- notes ----------------------------------------------------------------------------------------------------
  def note(n)
    return nil if n.nil? || n == :r || n == :rest
    return n if n.is_a?(::Numeric)
    m = n.to_s.downcase.match(/\A([a-g])([sb#]?)(-?\d)?\z/)
    __fail "unknown note #{n.inspect}" unless m
    v = NOTE_BASE[m[1]] + (m[2] == "s" || m[2] == "#" ? 1 : m[2] == "b" ? -1 : 0)
    12 * ((m[3] || 4).to_i + 1) + v
  end

  def note_range(a, b, step: 1) = Ring.new((note(a)..note(b)).step(step).to_a)

  def scale(root, name = :major, num_octaves: 1)
    iv = SCALES[name.to_sym] or __fail("unknown scale #{name.inspect}")
    r = note(root)
    out = []
    num_octaves.times do |o|
      pos = r + 12 * o
      out << pos
      iv.each { |i| pos += i; out << pos }
      out.pop unless o == num_octaves - 1
    end
    Ring.new(out)
  end

  def chord(root, name = :major, invert: 0, num_octaves: 1)
    iv = CHORDS[name.to_sym] or __fail("unknown chord #{name.inspect}")
    r = note(root)
    notes = (0...num_octaves).flat_map { |o| iv.map { |i| r + i + 12 * o } }
    invert.to_i.times { notes = notes.drop(1) + [notes.first + 12] }
    Ring.new(notes)
  end

  def midi_to_hz(n) = 440.0 * 2**((n - 69) / 12.0)
  def hz_to_midi(f) = 69 + 12 * ::Math.log2(f / 440.0)

  # ---- synths ---------------------------------------------------------------------------------------------------------
  def __def(base)
    @def_cache[base] ||= begin
      path = ::File.join(@defs_dir, "sonic-pi-#{base}.scsyndef")
      return nil unless ::File.file?(path)
      [::File.binread(path), Defs.params(path)]
    end
  end

  def __synth_def(name)
    base = name.to_s
    d = (NOT_SYNTH.include?(base) || base.start_with?("fx_")) ? nil : __def(base)
    __fail "unknown synth #{name.inspect}" unless d
    d
  end

  def __use_def(base)
    @used_defs[base] ||= __def(base)[0]
  end

  def __num(v, what)
    case v
    when ::Integer then v
    when ::Float then v
    when ::Rational then v.to_f
    when true then 1
    when false then 0
    else __fail "#{what} must be a number, not #{v.inspect}"
    end
  end

  def __opts(kind, base, params, opts, reserved)
    flat = []
    opts.each do |k, v|
      next if v.nil?
      ks = k.to_s
      __fail "#{kind} option #{k.inspect} is not understood by #{base}" unless params.include?(ks)
      __fail "#{kind} option #{k.inspect} is set by the harness" if reserved.include?(ks)
      flat << ks << __num(v, "option #{k.inspect}")
    end
    flat
  end

  def __voice(c, t, life)
    @voice_ends.reject! { |e| e <= t }
    __fail "more than #{MAX_VOICES} voices sound at once" if @voice_ends.size >= MAX_VOICES
    @voice_ends << t + life.to_r
  end

  def __new_node(def_name, t, group, flat)
    id = (@next_node += 1)
    __send_osc(t, "/s_new", def_name, id, 0, group, *flat)
    id
  end

  def play(n = nil, opts = {}, **kw)
    c = __ctx
    o = c.defaults.merge(opts).merge(kw)
    notes = n.is_a?(::Array) ? n : [n]
    base = c.synth.to_s
    code, params = __synth_def(c.synth)
    last = nil
    notes.each do |nn|
      v = note(nn)
      next if v.nil?
      v += c.transpose
      __use_def(base)
      po = params.include?("note") ? o.merge(note: v) : o
      flat = __opts("play", base, params, po, ["out_bus"]) + ["out_bus", c.out_bus]
      life = %w[attack decay sustain release].sum { |k| (o[k.to_sym] || (k == "release" ? 1 : 0)).to_f }
      __voice(c, c.t, life)
      last = Node.new(__new_node("sonic-pi-#{base}", c.t, 1, flat), base)
    end
    last
  end

  def play_pattern(notes, opts = {}, **kw)
    notes.each { |n| play(n, opts, **kw); sleep 1 }
    nil
  end

  def play_pattern_timed(notes, times, opts = {}, **kw)
    ts = times.is_a?(::Array) ? times : [times]
    __fail "play_pattern_timed needs a non-empty time list" if ts.empty?
    notes.each_with_index { |n, i| play(n, opts, **kw); sleep ts[i % ts.size] }
    nil
  end

  def play_chord(notes, opts = {}, **kw) = play(notes.to_a, opts, **kw)

  # ---- samples ------------------------------------------------------------------------------------------------------------
  def __sample_info(name)
    __fail "samples are chosen by name, as in sample :bd_haus (got #{name.inspect})" unless name.is_a?(::Symbol)
    nm = name.to_s
    __fail "unknown sample #{name.inspect}" unless @sample_names.include?(nm)
    @buffers[nm] ||= begin
      ch, frames, rate = Flac.info(::File.join(@samples_dir, "#{nm}.flac"))
      { buf: @buffers.size, channels: ch, frames: frames, rate: rate }
    end
  end

  def sample_duration(name, opts = {}, **kw)
    info = __sample_info(name)
    r = (opts.merge(kw)[:rate] || 1).to_f.abs
    info[:frames].to_f / info[:rate] / (r.zero? ? 1 : r) * __ctx.bpm.to_f / 60   # beats, as in Sonic Pi
  end

  def sample(name, opts = {}, **kw)
    c = __ctx
    o = opts.merge(kw)
    info = __sample_info(name)
    base = info[:channels] == 1 ? "basic_mono_player" : "basic_stereo_player"
    code, params = __def(base)
    __use_def(base)
    flat = __opts("sample", base, params, o, %w[out_bus buf]) + ["buf", info[:buf], "out_bus", c.out_bus]
    rate = (o[:rate] || 1).to_f.abs
    life = info[:frames].to_f / info[:rate] / (rate.zero? ? 1 : rate) + (o[:release] || 0).to_f
    __voice(c, c.t, life)
    Node.new(__new_node("sonic-pi-#{base}", c.t, 1, flat), base)
  end

  # ---- fx -----------------------------------------------------------------------------------------------------------------
  def __alloc_bus(t)
    b = FIRST_FX_BUS
    while b < MAX_AUDIO_BUS
      f = @bus_free_at[b]
      if f.nil? || f < t
        @bus_free_at[b] = ::Float::INFINITY
        return b
      end
      b += 2
    end
    __fail "too many fx running at once (no audio bus left)"
  end

  def with_fx(name, opts = {}, **kw, &blk)
    __fail "with_fx needs a block" unless blk
    c = __ctx
    o = opts.merge(kw)
    kill = o.delete(:kill_delay) || KILL_DELAY
    base = "fx_#{name}"
    d = NOT_FX.include?(base) ? nil : __def(base)
    __fail "unknown fx #{name.inspect}" unless d
    __use_def(base)
    bus = __alloc_bus(c.t)
    flat = __opts("fx", base, d[1], o, %w[in_bus out_bus]) + ["in_bus", bus, "out_bus", c.out_bus]
    id = (@next_node += 1)
    __send_osc(c.t, "/s_new", "sonic-pi-#{base}", id, 0, 2, *flat)
    saved = c.out_bus
    c.out_bus = bus
    begin
      blk.call(Node.new(id, base))
    ensure
      c.out_bus = saved
      done = c.t + kill.to_r
      __send_osc(done, "/n_free", id)
      @bus_free_at[bus] = done
    end
  end

  def control(node, opts = {}, **kw)
    __fail "control needs the value returned by play, sample or with_fx" unless node.is_a?(Node)
    d = __def(node.def_name)
    flat = __opts("control", node.def_name, d[1], opts.merge(kw), %w[out_bus in_bus buf])
    __send_osc(__ctx.t, "/n_set", node.id, *flat) unless flat.empty?
    nil
  end

  # ---- output ---------------------------------------------------------------------------------------------------------------
  def __score(out_path)
    end_s = @end.to_f
    setup = []
    @used_defs.keys.sort.each { |b| setup << [0.0, 1, 0, Osc.msg("/d_recv", @used_defs[b])] }
    mixer = __def("mixer") or ::Kernel.raise(SongError, "internal: sonic-pi-mixer.scsyndef missing")
    head = [[0.0, 0, 0, Osc.msg("/g_new", 1, 0, 0)], [0.0, 0, 0, Osc.msg("/g_new", 2, 3, 1)],
            [0.0, 0, 0, Osc.msg("/g_new", 3, 3, 2)], [0.0, 0, 0, Osc.msg("/d_recv", mixer[0])]]
    @buffers.sort_by { |_, i| i[:buf] }.each do |nm, i|
      head << [0.0, 1, 0, Osc.msg("/b_allocRead", i[:buf], ::File.join(@samples_dir, "#{nm}.flac"), 0, -1)]
    end
    head << [0.0, 2, 0, Osc.msg("/s_new", "sonic-pi-mixer", 900, 0, 3, "in_bus", MIXBUS, "out_bus", 0, "amp", @volume)]
    all = head + setup.map { |t, _, s, b| [t, 1, s, b] }
    @events.each { |t, pr, s, b| all << [t.to_f, pr, s, b] if t.to_f < end_s }
    steps = 60
    steps.times do |i|
      all << [end_s - FADE_S + FADE_S * i / steps, 6, 0, Osc.msg("/n_set", 900, "amp", @volume * (1.0 - (i + 1).to_f / steps))]
    end
    all << [end_s + END_TAIL_S, 9, 0, Osc.msg("/c_set", 0, 0)]
    all = all.each_with_index.sort_by { |e, idx| [e[0], e[1], e[2], idx] }.map(&:first)
    out = all.map { |t, _, _, m| b = Osc.bundle(t, m); [b.bytesize].pack("N") + b }.join
    ::File.binwrite(out_path, out)
    [all.size, @buffers.size, @used_defs.size]
  end
end

# -- the static scan ----------------------------------------------------------------------------------------------------------
def scan(source)
  prev = nil
  Ripper.lex(source).each do |(pos, type, tok, _)|
    line = pos[0]
    was = prev
    prev = type unless type == :on_sp
    case type
    when :on_ident
      next if was == :on_symbeg                    # :open is a symbol, not a call
      raise SongError, "unknown word '#{tok}' (line #{line}): not part of the sonicpi subset" if DENIED_WORDS.include?(tok)
    when :on_const
      raise SongError, "unknown word '#{tok}' (line #{line}): not part of the sonicpi subset" unless ALLOWED_CONSTS.include?(tok)
    when :on_kw
      raise SongError, "unknown word '#{tok}' (line #{line}): not part of the sonicpi subset" if DENIED_KW.include?(tok)
    when :on_backtick, :on_gvar, :on_cvar
      raise SongError, "unknown word '#{tok}' (line #{line}): not part of the sonicpi subset"
    when :on_op
      raise SongError, "unknown word '::' (line #{line}): not part of the sonicpi subset" if tok == "::"
    end
  end
  begin
    RubyVM::InstructionSequence.compile(source, LABEL)
  rescue SyntaxError => e
    line = e.message[/#{Regexp.escape(LABEL)}:(\d+)/, 1]
    raise SongError, "syntax error#{line ? " (line #{line})" : ""}: #{e.message.lines.map(&:strip).reject { |l| l.empty? || l.start_with?(LABEL) }.first.to_s[0, 120]}"
  end
end

if $PROGRAM_NAME == __FILE__
  song_path, out_path, seconds, seed, defs_dir, samples_dir = ARGV
  begin
    source = File.read(song_path)
    raise SongError, "the song is empty" if source.strip.empty?
    scan(source)
    song = Song.new(seconds: Rational(seconds.to_f.to_s), seed: seed.to_i, defs_dir: defs_dir, samples_dir: samples_dir)
    song.__run(source)
    n, b, d = song.__score(out_path)
    puts "wrote #{out_path} events=#{n} buffers=#{b} defs=#{d}"
  rescue SongError, StandardError, ScriptError => e
    msg = e.is_a?(SongError) ? e.message : "#{e.class}: #{e.message.lines.first.to_s.strip[0, 160]}"
    warn "sonicpi: #{msg}"
    exit 1
  end
end
