package TechnosSound;
#
# Reads songs of Technos's sound driver (Super Dodge Ball, River City Ransom) and writes txt/ and mid/ files.
# Checked against the driver: docs/nes-driver-check.md
#
# A song starts with FF and a list of voices: number (0 and 1 squares, 2 triangle, 3 noise) and address of the commands, up to FF.
# Lists without the first FF are sound effects.  The driver counts in ticks; the tempo says how many frames one takes.
#   00-3F     length of the notes from here on, in ticks
#   40-7F     note, in semitones (41 is Bb1), or a drum
#   80-BF nn  the same, with bits for this note: 80 it isn't let go, 40 it is let go after the ticks of C8 at the latest, 20 the second loudness is added
#   C2 C3 nn  tuning above the note, and change of it
#   C4 C5 nn  loudness, and change of it
#   C6 nn     second loudness
#   C7 nn     part of the length, in 1/256, after which notes are let go
#   C8 nn     see 80-BF
#   C9        rest
#   CC nn     tempo: 1/256 ticks per frame
#   CD aa     sound of the voice: address of the envelope, then the sound chip's first two registers.  For River City Ransom's noise: the drums
#   CE CF n aa  go to that address until this has been reached n times.  The two count on their own
#   D0 aa     go to that address
#   D1 aa, D2 call, return
#   D3        end
#   D4 nn     the sound chip's second register, a slide
#   D6 D7     no note is let go from here on, and back
#   D8 nn     transposition
#   D9 nn     start a sound effect
#   DA nn     do the next command so many times
# If a note isn't let go, the next one doesn't start the envelope again.  With the same pitch it is one longer note.
# An envelope has the first level, the level and the change per frame after the note is let go, and then pairs of a change
# per frame and the number of frames.  0 frames are forever.

use strict;
use MIDI;
use List::Util qw(max min);
use Exporter 'import';
our @EXPORT = ('extract');

my $PPQ = 480;
my $TICKS = 100_000;  # No song is this long
my @VOICES = ('Square 1', 'Square 2', 'Triangle', 'Noise');
my @NOTES = ('C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B');
my %COMMANDS = (0xc2 => ['Tuning', 1], 0xc3 => ['Change tuning', 1], 0xc4 => ['Loudness', 1], 0xc5 => ['Change loudness', 1],
                0xc6 => ['Second loudness', 1], 0xc7 => ['Let go after', 1], 0xc8 => ['Let go at the latest after', 1], 0xc9 => ['Rest', 0],
                0xcc => ['Tempo', 1], 0xcd => ['Sound', 2], 0xce => ['Repeat', 3], 0xcf => ['Repeat', 3], 0xd0 => ['Go to', 2], 0xd1 => ['Call', 2],
                0xd2 => ['Return', 0], 0xd3 => ['End', 0], 0xd4 => ['Sweep', 1], 0xd6 => ['Slurred', 0], 0xd7 => ['Not slurred', 0], 0xd8 => ['Transpose', 1],
                0xd9 => ['Sound effect', 1], 0xda => ['Repeat the next command', 1]);

our $song;
my ($data, %game);

sub byte { return unpack 'C', substr $data, $_[0] - 0x8000, 1; }
sub word { return unpack 'v', substr $data, $_[0] - 0x8000, 2; }
sub signed { return $_[0] > 0x7f ? $_[0] - 0x100 : $_[0]; }

# extract(file => .nes file, bank => 16 KB bank, songs => address of the table of songs,
#         titles => {number of the song, from 1 => [title, ticks per quarter note]}, drums => \&function)
# drums gives the GM drum for the note and the address of the sound of a noise.  With drum_sounds the noise voice has a table of drums
# of four bytes, as in River City Ransom.
sub extract {
  %game = @_;
  open my $nes, '<', $game{file} or die "couldn't open $game{file}: $!\n";
  binmode $nes;
  seek $nes, 0x10 + 0x4000 * $game{bank}, 0;
  read $nes, $data, 0x4000;
  foreach $song (sort {$a <=> $b} keys %{$game{titles}}) {
    printf STDERR "%02x ", $song;
    my $name = sprintf '%02x-%s', $song, $game{titles}{$song}[0];
    my ($voices, $tempos, $loop, $read) = play();
    write_text("txt/$name", $read);
    write_midi("mid/$name.mid", $voices, $tempos, $loop);
  }
  print STDERR "\n";
}

# Addresses of the voices
sub starts {
  my @starts;
  for (my $at = word($game{songs} + 2 * ($song - 1)) + 1; byte($at) != 0xff && byte($at) < 4; $at += 3) {
    $starts[byte($at)] = word($at + 1);
  }
  return @starts;
}

# Returns the notes of each voice as {start, length, ticks until it is let go, note, sound, level, slurred}, the tempos as [tick, tempo],
# the first and last tick + 1 of the loop if there is one, or 0 and the length, and the commands read as {address => [voice, bytes]}
sub play {
  my @v = map { $_ && {p => $_, wait => 1, part => 0xf0, map { $_ => 0 } qw(length gate left loudness second latest transpose slurred accent
                       count_ce count_cf return times on note sound state level held out)} } starts();
  my ($tempo, $sum, $tick) = (0xff, 0xff, 0);
  my (@notes, @tempos, %read, %seen, @loop, %jumps);
  my $pass = [0, 0];  # The longest loop of a pitched voice: its length and the end of the first pass
  @notes = map { [] } @v;

  # One command.  Returns whether time passes
  my $command = sub {
    my ($v) = @_;
    my $s = $v[$v];
    my $at = $s->{p}++;
    my $c = byte($at);
    my $part = sub { $s->{gate} = max(1, $s->{length} * $s->{part} >> 8); };
    my $passes = 0;
    if ($c < 0x40) {
      $s->{length} = $c;
      &$part;
    } elsif ($c < 0xc0) {
      my $note = $c + $s->{transpose} & 0x3f;
      @$s{qw(left wait accent)} = ($s->{slurred} ? 0xff : $s->{gate}, $s->{length}, 0);
      if ($c >= 0x80) {
        my $bits = byte($s->{p}++);
        $s->{left} = min($s->{length}, $s->{latest}) if $bits & 0x40;
        $s->{left} = 0xff if $bits & 0x80;
        $s->{accent} = 1 if $bits & 0x20;
      }
      my $last = $notes[$v][-1];
      if ($s->{on} && $note == $s->{note}) {
        $last->{gate} = $last->{length} + $s->{left};
        $last->{length} += $s->{length};
      } else {
        push @{$notes[$v]}, {start => $tick, length => $s->{length}, gate => $s->{left}, note => $note, sound => $s->{sound}, slurred => $s->{on}, level => 0, frames => 0};
      }
      $s->{start} = 1 unless $s->{on};
      @$s{qw(on note)} = (1, $note);
      $passes = 1;
    } else {
      my ($name, $bytes) = @{$COMMANDS{$c} || die sprintf "command %02x in song %02x at %04x\n", $c, $song, $at};
      my $value = byte($s->{p});
      my $address = word($s->{p} + ($bytes == 3));
      $s->{p} += $bytes;
      if ($c == 0xc4) { $s->{loudness} = $value; }
      elsif ($c == 0xc5) { $s->{loudness} = $s->{loudness} + $value & 0xff; }
      elsif ($c == 0xc6) { $s->{second} = $value; }
      elsif ($c == 0xc7) { $s->{part} = $value; &$part; }
      elsif ($c == 0xc8) { $s->{latest} = $value; }
      elsif ($c == 0xc9) { @$s{qw(wait on off)} = ($s->{length}, 0, 1); $passes = 1; }
      elsif ($c == 0xcc) { $tempo = $value; push @tempos, [$tick, $tempo]; }
      elsif ($c == 0xcd) { @$s{qw(sound silence)} = ($address, !($v == 3 && $game{drum_sounds})); }
      elsif ($c == 0xce || $c == 0xcf) {
        my $count = sprintf 'count_%02x', $c;
        $s->{$count} ||= $value;
        $s->{p} = $address if --$s->{$count};
      }
      elsif ($c == 0xd0) {
        $s->{p} = $address;
        my $last = $jumps{$v}{$at};
        $pass = [$tick - $last, $last] if $last && $v < 3 && $tick - $last > $pass->[0];
        $jumps{$v}{$at} = $tick;
      }
      elsif ($c == 0xd1) { @$s{qw(return p)} = ($s->{p}, $address); }
      elsif ($c == 0xd2) { $s->{p} = $s->{return}; }
      elsif ($c == 0xd3) { @$s{qw(p on off)} = (0, 0, 1); $passes = 1; }
      elsif ($c == 0xd6 || $c == 0xd7) { @$s{qw(slurred on off)} = ($c == 0xd6, 0, 1); }
      elsif ($c == 0xd8) { $s->{transpose} = $value; }
      elsif ($c == 0xda) { @$s{qw(times again)} = ($value, $s->{p}); }
    }
    $read{$at} ||= [$v, max(1, ($s->{p} || 0) > $at && $s->{p} - $at < 3 && $c < 0xc0 ? $s->{p} - $at : 1 + ($c >= 0xc0 && $COMMANDS{$c}[1]))];
    if ($c != 0xda && $s->{times}) {
      $s->{p} = $s->{again} if --$s->{times};
    }
    return $passes;
  };

  # The loudness of this frame
  my $envelope = sub {
    my ($v) = @_;
    my $s = $v[$v] or return;
    return if $v == 2;
    # A square without a sound keeps that of the song before.  The other square's is likely
    my $sound = $s->{sound} || $v == 1 && $v[0]{sound};
    my $at = $sound && word($sound + ($v == 3 && $game{drum_sounds} ? 4 * $s->{note} : 0));
    return unless $at;
    my $next = sub {
      my ($place) = @_;
      my $frames = byte($at + $place + 1);
      @$s{qw(state held)} = ($frames ? "hold $place" : byte($at + $place) ? "move $place" : 'done', $frames);
    };
    $s->{state} ||= 'done';
    $s->{state} = 'let go' if delete $s->{off};
    $s->{out} = 0 if delete $s->{silence};
    $s->{state} = 'start' if delete $s->{start};
    my $steady = $s->{state} eq 'done';
    if ($s->{state} eq 'start') {
      $s->{level} = byte($at);
      &$next(3);
    } elsif ($s->{state} eq 'let go') {
      $s->{level} = min($s->{level}, byte($at + 1));
      $s->{state} = 'move 2';
    } elsif ($s->{state} =~ /(hold|move) (\d+)/) {
      my $level = $s->{level} + signed(byte($at + $2));
      if ($1 eq 'hold') {
        $s->{level} = $level & 0xff;
        &$next($2 + 2) unless --$s->{held};
      } else {
        $s->{level} = max(0, min(0xff, $level));
        $s->{state} = 'done' if $level != $s->{level};
      }
    }
    # Once the envelope is done, a new loudness has no effect
    $s->{out} = $s->{level} * ($s->{loudness} + 1 + ($s->{accent} && $s->{second}) & 0xff) >> 11 unless $steady;
    my $note = $notes[$v][-1] or return;
    $note->{level} = max($note->{level}, $s->{out}) if $note->{frames}++ < 8;
  };

  while ($tick < $TICKS) {
    &$envelope($_) foreach 0 .. $#v;
    $sum += $tempo;
    next if $sum < 0x100;
    $sum -= 0x100;
    foreach my $v (reverse grep { $v[$_] && $v[$_]{p} } 0 .. $#v) {
      my $s = $v[$v];
      if (!($s->{left} = $s->{left} - 1 & 0xff) && $s->{on}) {
        @$s{qw(on off)} = (0, 1);
      }
      next if --$s->{wait};
      $s->{accent} = 0;
      while (!&$command($v)) { }
    }
    last unless grep { $_ && $_->{p} } @v;
    # The song repeats if everything is as it was at another time
    my $state = join ' ', $tempo, map { my $s = $_; $s ? map { $s->{$_} || 0 } qw(p wait left length gate part loudness second latest transpose slurred
                                                                                  count_ce count_cf return times on note sound) : () } @v;
    if (defined $seen{$state}) {
      @loop = ($seen{$state}, $tick);
      last;
    }
    $seen{$state} = $tick++;
  }
  die sprintf "song %02x has no end\n", $song if $tick == $TICKS;
  # Where drums of another length make the whole very long, they are written as they sound in the first pass
  @loop = ($pass->[1] - $pass->[0], $pass->[1]) if @loop && $pass->[0] && $loop[1] - $loop[0] > 2 * $pass->[0];
  return (\@notes, \@tempos, @loop ? first_loop(\@notes, @loop) : [0, $tick], \%read);
}

# The loop can start earlier than where everything is as before, on a beat, if the notes are the same.  Notes that go on past its end are cut
sub first_loop {
  my ($notes, $start, $end) = @_;
  my $length = $end - $start;
  my %at;
  foreach my $v (0 .. $#$notes) {
    push @{$at{$_->{start}}}, join ' ', $v, @$_{qw(note length sound)} foreach @{$notes->[$v]};
  }
  my $same = sub { my ($time) = @_; return join(',', @{$at{$time} || []}) eq join(',', @{$at{$time + $length} || []}); };
  my $first = $start;
  $first-- while $first && &$same($first - 1);
  $first++ while $first % $game{titles}{$song}[1] && $first < $start;
  $start = $first;
  $end = $start + $length;
  foreach my $voice (@$notes) {
    @$voice = grep { $_->{start} < $end } @$voice;
    $_->{length} = min($_->{length}, $end - $_->{start}) foreach @$voice;
  }
  return [$start, $end, 1];
}

# The notes are 24 cents lower than their names
sub key {
  my ($v, $note) = @_;
  return $note + 33 - ($v == 2 ? 12 : 0);
}

sub write_midi {
  my ($file, $voices, $tempos, $loop) = @_;
  my $quarter = $game{titles}{$song}[1];
  my $ticks = sub { return int($_[0] * $PPQ / $quarter + 0.5); };
  my ($start, $end, $repeats) = @$loop;
  my @tracks = [map { ['set_tempo', &$ticks($_->[0]), int($quarter * 256 / $_->[1] * 1e6 / 60 + 0.5)] } grep { $_->[0] < $end } @$tempos];
  push @{$tracks[0]}, ['marker', &$ticks($start), 'loopStart'], ['marker', &$ticks($end), 'loopEnd'] if $repeats;
  foreach my $v (0 .. $#$voices) {
    my @events;
    foreach (@{$voices->[$v]}) {
      my $level = $v == 2 ? 9 : $_->{level} or next;
      my $key = $v == 3 ? $game{drums}->(@$_{qw(note sound)}) : key($v, $_->{note});
      next unless $key;
      my $at = &$ticks($_->{start});
      push @events, ['note', $at, &$ticks($_->{start} + $_->{length}) - $at, $v == 3 ? 9 : $v, $key, int(127 * sqrt($level / 15) + 0.5)];
    }
    push @tracks, [['track_name', 0, $VOICES[$v]], @events] if @events;
  }
  my $opus = MIDI::Opus->new({format => 1, ticks => $PPQ});
  $opus->tracks(map { MIDI::Track->new({events_r => scalar MIDI::Score::score_r_to_events_r($_)}) } @tracks);
  $opus->write_to_file($file);
}

sub write_text {
  my ($file, $read) = @_;
  open my $out, '>', $file or die "couldn't open $file: $!\n";
  printf $out "Song %02x @ %04x\n", $song, word($game{songs} + 2 * ($song - 1));
  my @starts = starts();
  my %starts = map { $starts[$_] => $VOICES[$_] } grep { $starts[$_] } 0 .. $#starts;
  my $end = 0;
  foreach my $at (sort {$a <=> $b} keys %$read) {
    my ($v, $bytes) = @{$read->{$at}};
    print $out $starts{$at} ? "\n$starts{$at}\n" : $at != $end ? "\nPart\n" : '';
    $end = $at + $bytes;
    my $c = byte($at);
    my $text = $c < 0x40 ? "Length $c" : $c < 0xc0 ? ($v == 3 ? sprintf('Drum %02x', $c & 0x3f) : do { my $key = key($v, $c & 0x3f); $NOTES[$key % 12] . (int($key / 12) - 1) })
             : $COMMANDS{$c}[0];
    $text .= sprintf ' %d times', byte($at + 1) if $c == 0xce || $c == 0xcf || $c == 0xda;
    $text .= sprintf ' %04x', word($at + ($c == 0xce || $c == 0xcf ? 2 : 1)) if $c == 0xcd || $c >= 0xce && $c <= 0xd1;
    $text .= ' ' . ($c == 0xc3 || $c == 0xc5 || $c == 0xd8 ? signed(byte($at + 1)) : byte($at + 1)) if $c >= 0xc0 && $c != 0xda && $COMMANDS{$c}[1] == 1;
    printf $out "  %04x  %-12s %s\n", $at, join(' ', map { sprintf '%02x', byte($at + $_) } 0 .. $bytes - 1), $text;
  }
  close $out;
}

1;
