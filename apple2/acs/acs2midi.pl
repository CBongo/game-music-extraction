#!/usr/bin/perl
#
# ACS2MIDI (Apple II) - convert Apple II Adventure Construction Set music to MIDI
#
# The Apple counterpart of ../../c64/acs/acs2midi.pl. The song bytes are the C64 ones translated
# to a new command set, played by one of three drivers the game picks at startup (speaker,
# Mockingboard, Cricket). This reads either a memory grab of the running game or the boot disk.
#
# usage: acs2midi.pl [options] <input> [song ...]
#   <input>  a memory grab "file@base" (hex base, e.g. acs_snap1.bin@0400; must cover
#            $0400-$82FF), or disk 1A as a .dsk (DOS-order image of the 4am crack)
#   song     song numbers in hex, as in the C64 tool (default: all 30)
# options:
#   -d speaker|mockingboard   driver to read from a .dsk (default mockingboard); a grab is
#                             detected from its driver code
#   -o dir                    output directory (default mid-<driver>)
#   -l n                      play an endless theme's loop n times (default 1)
#   -t n                      transpose by n semitones (default 0)
#   -a                        write the pitch the Mockingboard actually sounds, a semitone flat;
#                             by default its notes are raised to the canonical (C64) pitch
#
# Where the driver lives (disk 1A, load-table entries 9 and 16; every 16-bit word of .dsk sector
# N = track*16+sector is XORed with N, little-endian). The game adds v * the entry's sector
# count for driver v: 0 speaker, 1 Mockingboard, 2 Cricket.
#   $0400-$07FF  sectors $1EA + 4v   interpreter, start-song routine, sound effects
#   $7900-$82FF  sectors $1FA + 10v  sound output, tables, song table and songs
#
# Song bytes (the interpreter at $0418; x = (b >> 2) & 3, x = 3 meaning all voices):
#   1nnnnnnn d       NOTE n on voice d&3; length L = d bits 2-5 ticks; d bit 6 = hold (gate
#                    16 ticks); d bit 7 = last note of the event: sound it for L ticks
#   00 / 0C          NOP / SLIDETICK (add each voice's slide step to its period; 1-tick event)
#   10 x / 08 v / 04 v   TEMPO / ENVPERIOD / ENVSHAPE
#   00 00 xx 10 v    VOLUME voice x = v          01 00 xx 10 v  SLIDE voice x step #v
#   00 01 xx 10      NOISE ON voice x            00 10 xx 10    NOISE OFF voice x
#   00 11 xx 10      TONE OFF voice x            00 cccc 01 v   COUNTER c = v
#   01 nnnn 11       WAIT n ticks                07             RESETVOICES (silence)
#   0F               END                         03             if counter 3: sound notes set since the last event, END
#   0B c lo hi       LOOP: decrement counter c, jump to hi:lo if not 0
#
# How it is timed. The driver writes the sound-chip registers once at the start of each event,
# then waits L ticks. Each tick also counts down each voice's gate (L, or 16 when held), and a
# voice whose gate runs out goes quiet at the next event start. This program runs the same
# model. A tick is tempo * 1284 cycles on the Mockingboard (tempo table at $79E8), and
# writing the registers takes 2400 more per event. On the speaker a tick of rest is tempo *
# 17991 cycles (table $7A81), but a note lasts a number of clicks that the driver works out from
# its pitch, mostly 6 to 16% less than that. Both add 37 cycles per tick for each unit of the
# tempo number, where tempo 0 counts as 256. Notes stay on an even grid here, and the tempo of
# each section makes it as long as in the game. tools/acs_apple_driver_check.py compares the
# result with the running driver.
# One tick is a MIDI sixteenth (12 of 48 ticks per quarter), as in the C64 tool.
#
# Pitch comes from the driver's own period table. The speaker plays one voice by toggling
# $C030, and this models its three timing loops ($79B0, $79CB, $79E3): note n is MIDI n+12,
# as in the C64 tool. For the Mockingboard the textbook AY-3-8910 rate, 1020484 / (16 * period)
# Hz, puts note n at MIDI n+23, but an ear check in AppleWin (owner, 2026-12-13) heard Endless
# Fantasy open on E4 (329 Hz), not E5, and the speaker build end on G#4 (415 Hz) as modelled.
# So the Mockingboard plays one octave below that formula, note n as MIDI n+11, a semitone
# under the speaker. Why the octave is unexplained; $MB_OCTAVE below carries the correction.
# MAME plays it at the formula's pitch, E5 (657 Hz, measured 2026-12-28), so this is an open
# question. It only matters with -a: the default is the C64's key either way.
# The C64 version is canonical (owner, 2026-12-13: it opens Endless Fantasy on F4, 349 Hz, as
# the speaker build does), so by default the Mockingboard output is raised that semitone
# ($MB_CANON) to the canonical key; -a keeps the flat pitch the Mockingboard really plays.
#
# A NOTE starts a new MIDI note, except a held note followed by the same pitch, which is tied.
# Slides become pitch bend (range 12 semitones), or a new note beyond that. Noise and the AY
# envelope are not converted. The speaker sounds voice 0 only; so does this output for it.
#
# Written for ghidra-retro-machines bead grm-1.10.22.1 (2026-12-13).

use strict;
use warnings;
use Getopt::Std;
use File::Path qw(make_path);
use MIDI;

my $CLK = 1020484;     # on average: every 65th cycle is longer
my $MB_OCTAVE = -12;   # measured: see the pitch note above
my $MB_CANON = 1;      # the Mockingboard table sits a semitone under the canonical C64 key
my @TITLES = ('Skitter Down', 'Woop Woop', 'Blastoff', 'Blip', 'Razz',
              'Tap', 'Kabloom', 'Blowie', 'Kablowie', 'Tweeter',
              'Skitter Up', 'Zoop Zoop', 'Dusk', 'Endless Fantasy',
              'Endless Spy-Mystery', 'Endless Sci-Fi', 'Endless Suite',
              '1 Voice Fugue', '2 Voice Fugue', '3 Voice Fugue',
              'Fugue Finale', 'Fanfare', 'Heroic Theme', 'Departure',
              'Travelling', 'Battle', 'Death Blow', 'Dirge', 'Return',
              'Closing');

my %opt = (d => 'mockingboard', l => 1, t => 0);
getopts('ad:o:l:t:', \%opt) or die "bad options; see the header of $0\n";
my $input = shift @ARGV or die "usage: $0 [-a] [-d driver] [-o dir] [-l loops] [-t semis] <grab\@base | disk1A.dsk> [song ...]\n";
$MB_CANON = 0 if $opt{a};

my $mem = "\0" x 0x10000;
if ($input =~ /^(.*)\@([0-9a-fA-F]+)$/) {
  my ($path, $base) = ($1, hex $2);
  my $d = slurp($path);
  substr($mem, $base, length $d) = $d;
} else {
  my %v = (speaker => 0, mockingboard => 1);
  defined $v{$opt{d}} or die "-d must be speaker or mockingboard (the Cricket's clock is not known)\n";
  my $dsk = slurp($input);
  load_entry($dsk, 0x0400, 0x1EA + 4 * $v{$opt{d}}, 4);
  load_entry($dsk, 0x7900, 0x1FA + 10 * $v{$opt{d}}, 10);
}

my $drv = substr($mem, 0x7900, 0x200);
my $device = $drv =~ /\xae\x30\xc0/ ? 'speaker'
           : $drv =~ /\x91\xe4/      ? 'mockingboard'
           : die "no speaker or Mockingboard driver at \$7900 (Cricket or wrong base?)\n";
my $interp = substr($mem, 0x0400, 0x400);
my $songtab = find_addr($interp, qr/\x0a\xaa\xbd(..)\x85\xe2/s, 'start-song routine');
my $pertab  = find_addr($interp, qr/\x0a\xa8\xb9(..)\x9d\x95\x06/s, 'note period lookup');
my $slidetab = find_addr($interp, qr/\x0a\xa8\xb9(..)\x9d\x8f\x06/s, 'slide step lookup');
my $tempotab = find_addr($interp, qr/\xaa\xbd(..)\x8d\x82\x06/s, 'tempo lookup');
# clicks per tick for each period, speaker only
my $clicktab = $device eq 'speaker' ? find_addr(substr($mem, 0x7900, 0x200), qr/\xa2\x10\xbd(..)\x8d\xa0\x06/s, 'click table') : 0;
my $masktab = find_addr($interp, qr/\x6a\x90\x14\xbd(..)\x0d\x9c\x06/s, 'tone-off mask');
printf STDERR "%s driver: songs \$%04X, periods \$%04X, tempo \$%04X\n",
  $device, $songtab, $pertab, $tempotab;

my @dosong = @ARGV ? map { hex } @ARGV : (0 .. $#TITLES);
my $outdir = $opt{o} // "mid-$device";
make_path($outdir);

for my $song (@dosong) {
  my ($opus, $notes, $skipped) = convert($song);
  my $file = sprintf "%s/%02X - %s.mid", $outdir, $song, $TITLES[$song];
  $opus->write_to_file($file);
  printf STDERR " %02X %-20s %4d notes%s\n", $song, $TITLES[$song], $notes,
    $skipped ? " ($skipped out of MIDI range, skipped)" : '';
}

sub slurp {
  my ($f) = @_;
  open my $fh, '<:raw', $f or die "$f: $!\n";
  local $/;
  return <$fh>;
}

sub load_entry {
  my ($dsk, $addr, $sector, $count) = @_;
  for my $i (0 .. $count - 1) {
    my $n = $sector + $i;
    my $s = substr($dsk, $n * 256, 256);
    length $s == 256 or die "disk too short for sector $n\n";
    my $key = pack 'v', $n;
    substr($mem, $addr + $i * 256, 256) = $s ^ ($key x 128);
  }
}

sub find_addr {
  my ($code, $re, $what) = @_;
  $code =~ $re or die "$what not found in the \$0400 interpreter\n";
  return unpack 'v', $1;
}

sub rb { return ord substr($mem, $_[0] & 0xFFFF, 1) }
sub rw { return rb($_[0]) | rb($_[0] + 1) << 8 }

# Pitch the driver plays for a period, as a fractional MIDI note (undef: silent).
sub pitch {
  my ($p) = @_;
  my $f;
  if ($device eq 'mockingboard') {
    $p &= 0xFFF;
    return undef unless $p;
    $f = $CLK / (16 * $p);
    return 69 + 12 * log($f / 440) / log(2) + $MB_OCTAVE + $MB_CANON;
  } else {
    return undef unless $p;
    my ($a, $k);
    if    ($p < 0x100) { ($a, $k) = ($p, 5) }
    elsif ($p < 0x400) { ($a, $k) = (($p - 3) >> 2, 20) }
    else               { ($a, $k) = (($p - 15) >> 4, 80) }
    $a &= 0xFF;
    $a ||= 256;
    $f = $CLK / (2 * ($k * $a + 10));
  }
  return 69 + 12 * log($f / 440) / log(2);
}

# Cycles the driver takes for an event of $len ticks, with its sound (speaker: of period $p, or
# undef for a rest). $number is the tempo number.
sub event_cycles {
  my ($number, $len, $p) = @_;
  my $tempo = rb($tempotab + $number);
  my $extra = $len * (173 + 37 * ($number || 256));   # counting down the gates and the playing time
  return $extra + $len * 1284 * $tempo + 2400 if $device eq 'mockingboard';
  return $extra + $len * 17991 * $tempo unless $p;
  my ($a, $k, $shift) = $p < 0x100 ? ($p, 5, 2) : $p < 0x400 ? (($p - 3) >> 2, 20, 4) : (($p - 15) >> 4, 80, 6);
  $a &= 0xFF;
  my $n = rb($clicktab + ($a >> 2 > 16 ? $a >> 2 : 16));
  for my $times ($tempo, $len) {
    my $one = $n;
    for (2 .. $times) {
      $n += $one;
      if ($n > 0xFFFF) { $n = ($n & 0xFFFF) >> 2; last }   # the driver gives up here
    }
  }
  $n >>= $shift;
  $n++ unless $n & 0xFF;
  return $n * ($k * ($a || 256) + 10) + $extra + 700;
}

sub convert {
  my ($song) = @_;
  my $pc = rw($songtab + 2 * $song);
  my $voices = $device eq 'speaker' ? 1 : 3;

  # driver state: periods, slides, volumes, mixer, gates, counters, event length
  my @per = (0, 0, 0);
  my @slide = (0, 0, 0);
  my @vol = (0, 0, 0);
  my $mixer = 0x3F;
  my @gate = (0x80, 0x80, 0x80);
  my %ctr;
  my $len = 0;
  my @retrig = (0, 0, 0);   # NOTE seen for the voice in this event
  my @hold = (0, 0, 0);     # hold bit of the voice's last NOTE
  my @prevhold = (0, 0, 0);

  # MIDI state per voice: sounding note [start, key, velocity, bend]
  my @on;
  my @score = map { [['track_name', 0, "Voice $_"],
                     ['control_change', 0, $_, 101, 0], ['control_change', 0, $_, 100, 0],
                     ['control_change', 0, $_, 6, 12], ['control_change', 0, $_, 38, 0]] } 0 .. 2;
  my $tempo = 5;
  my @sections = ([0, 0, 0]);   # start, ticks and cycles for each tempo
  my ($t, $notes, $skipped) = (0, 0, 0);
  my %seen;

  my $off = sub {
    my ($v) = @_;
    my $n = $on[$v] or return;
    push @{$score[$v]}, ['note', $n->[0], $t - $n->[0], $v, $n->[1], $n->[2]] if $t > $n->[0];
    push @{$score[$v]}, ['pitch_wheel_change', $t, $v, 0] if $n->[3];
    undef $on[$v];
  };
  my $start = sub {
    my ($v, $p, $vel) = @_;
    my $key = int($p + $opt{t} + 0.5);
    if ($key < 0 || $key > 127) { $skipped++; return }
    $on[$v] = [$t, $key, $vel, 0];
    $notes++;
  };
  # an event starts now: the driver writes its registers, then waits $ev ticks
  my $event = sub {
    my ($ev) = @_;
    $ev ||= 256;
    for my $v (0 .. $voices - 1) {
      my $p = pitch($per[$v]);
      my $vel = $device eq 'speaker' ? 100 : ($vol[$v] & 0x10) ? 120 : ($vol[$v] & 15) * 8;
      my $audible = !($mixer & (1 << $v)) && defined $p && $vel > 0;
      if (!$audible) { $off->($v); next }
      my $n = $on[$v];
      if ($n && $retrig[$v] && !($prevhold[$v] && int($p + $opt{t} + 0.5) == $n->[1] && !$n->[3])) {
        $off->($v);
        undef $n;
      }
      if (!$n) { $start->($v, $p, $vel); next }
      my $bend = $p + $opt{t} - $n->[1];
      if (abs($bend) > 12) {
        $off->($v);
        $start->($v, $p, $vel);
      } else {
        my $w = int($bend / 12 * 8192 + ($bend < 0 ? -0.5 : 0.5));
        $w = 8191 if $w > 8191;
        if ($w != $n->[3]) {
          push @{$score[$v]}, ['pitch_wheel_change', $t, $v, $w];
          $n->[3] = $w;
        }
      }
    }
    @retrig = (0, 0, 0);
    my $mixed = $mixer;
    for (1 .. $ev) {
      for my $v (0 .. 2) {
        $gate[$v] = ($gate[$v] - 1) & 0xFF;
        $mixer |= rb($masktab + $v) if $gate[$v] & 0x80;
      }
    }
    $sections[-1][1] += $ev;
    $sections[-1][2] += event_cycles($tempo, $ev, $mixed & 1 ? undef : $per[0]);
    $t += $ev * 12;
    $len = 0;
  };

  my $reset = sub {
    @per = (0, 0, 0);
    @vol = (0, 0, 0);
    $mixer = 0x3F;
  };

  while (1) {
    my $key = join ',', $pc, map { "$_=$ctr{$_}" } sort keys %ctr;
    last if ++$seen{$key} > $opt{l};
    my $b = rb($pc);
    my $x = ($b >> 2) & 3;
    my @vx = $x == 3 ? (0 .. 2) : ($x);
    if ($b & 0x80) {
      my $d = rb($pc + 1);
      $pc += 2;
      my $v = $d & 3;
      $per[$v] = rw($pertab + 2 * ($b & 0x7F));
      $len = ($d >> 2) & 15;
      $gate[$v] = $d & 0x40 ? 0x10 : $len;
      $mixer &= rb($masktab + 6 + $v);
      $retrig[$v] = 1;
      $prevhold[$v] = $hold[$v];
      $hold[$v] = $d & 0x40;
      $event->($len) if $d & 0x80;
      next;
    }
    my $op1 = rb($pc + 1);
    if (($b & 3) == 2) {
      my $k = ($b >> 4) & 7;
      if ($k == 0) { $vol[$_] = $op1 for @vx; $pc += 2 }
      elsif ($k == 4) { $slide[$_] = rw($slidetab + 2 * $op1) for @vx; $pc += 2 }
      elsif ($k == 1) { $mixer &= rb($masktab + 9 + $x); $pc++ }
      elsif ($k == 2) { $mixer |= rb($masktab + 3 + $x); $pc++ }
      elsif ($k == 3) { $mixer |= rb($masktab + $x); $pc++ }
      else { die sprintf "song %02X: unknown voice op \$%02X at \$%04X\n", $song, $b, $pc }
    } elsif (($b & 3) == 0) {
      if ($b == 0x10) {
        $tempo = $op1;
        push @sections, [$t, 0, 0];
        $pc += 2;
      } elsif ($b == 0x08 || $b == 0x04) {
        $pc += 2;
      } elsif ($b == 0x0C) {
        $pc++;
        $per[$_] = ($per[$_] + $slide[$_]) & 0xFFFF for 0 .. 2;
        @gate = (1, 1, 1);
        $len = 1;
        $event->(1);
      } elsif ($b == 0x00) {
        $pc++;
      } else { die sprintf "song %02X: unknown byte \$%02X at \$%04X\n", $song, $b, $pc }
    } elsif (($b & 3) == 1) {
      $ctr{$b >> 2} = $op1;
      $pc += 2;
    } elsif ($b & 0x40) {
      $pc++;
      $len = ($b >> 2) & 15;
      $event->($len);
    } elsif ($b == 0x07) {
      $pc++;
      $reset->();
    } elsif ($b == 0x0F) {
      last;
    } elsif ($b == 0x03) {
      $pc++;
      if ($ctr{3}) { $event->($len) if $len; last }   # sounds notes that no event has played yet
    } elsif ($b == 0x0B) {
      my $c = $op1;
      $ctr{$c} = (($ctr{$c} // 0) - 1) & 0xFF;
      $pc = $ctr{$c} ? rw($pc + 2) : $pc + 4;
    } else { die sprintf "song %02X: unknown byte \$%02X at \$%04X\n", $song, $b, $pc }
  }
  $off->($_) for 0 .. 2;

  my @cscore = map { ['set_tempo', $_->[0], int(4e6 * $_->[2] / $_->[1] / $CLK)] } grep { $_->[1] } @sections;
  my $opus = MIDI::Opus->new({format => 1, ticks => 48});
  push @{$opus->tracks_r}, MIDI::Track->new({events_r => scalar MIDI::Score::score_r_to_events_r(\@cscore)});
  for my $v (0 .. $voices - 1) {
    push @{$opus->tracks_r},
      MIDI::Track->new({events_r => scalar MIDI::Score::score_r_to_events_r($score[$v])});
  }
  return ($opus, $notes, $skipped);
}
