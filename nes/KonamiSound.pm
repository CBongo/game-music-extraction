package KonamiSound;
#
# Reads songs of Konami's sound driver of 1987 to 1989 (Life Force, Contra, Castlevania II, TMNT) and writes txt/ and mid/ files.
# Checked against the driver: docs/nes-driver-check.md
#
# A song is up to four consecutive entries of the table of sounds, for two squares, triangle and percussion.  Each has its own list
# of commands:
#   0n-Bn    note, C to B, and the length: n + 1 units
#   Cn       rest
#   Dn ...   frames per unit.  For a square then the duty cycle and volume, the envelope and the release; for the triangle its counter
#   E0-E5    octave
#   FD aa    call: play the part at that address, up to its FF
#   FE n aa  go to that address until this has been reached n times.  FF is forever
#   FF       end of the part or the voice
# The percussion has only D (without more bytes), F, and a drum in place of the note.
# What the other bytes do depends on the game: see command().
#
# Some written notes only shape the sound of another.  joined() makes one note of them.  With the argument "plain" on the command
# line, the MIDI files have every note as written, in plain/, for the comparison with the driver.

use strict;
use MIDI;
use CapcomSound ();
use Exporter 'import';
our @EXPORT = ('extract');

my $PPQ = 480;
my $BEND_RANGE = 24;
my @VOICES = ('Square 1', 'Square 2', 'Triangle', 'Noise', 'Samples', 'Toms');
my @NOTES = ('C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B');

our $song;
my ($data, %game);

sub byte { return unpack 'C', substr $data, $_[0] - 0x8000, 1; }
sub word { return unpack 'v', substr $data, $_[0] - 0x8000, 2; }

# extract(data => the 16 KB at $8000, format => 'lifeforce', 'contra', 'cv2' or 'tmnt', sounds => address of the table of sounds,
#         envelopes => address of the table of envelopes, titles => {number of the first sound => [title, frames per quarter note]},
#         drums => {drum => [GM drum on the noise channel, GM drum that is a sample]})
# In place of the frames per quarter note can be a list of [first frame, frames per quarter note].
sub extract {
  %game = @_;
  $data = $game{data};
  $game{plain} = grep { $_ eq 'plain' } @ARGV;
  foreach $song (sort {$a <=> $b} keys %{$game{titles}}) {
    printf STDERR "%02x ", $song;
    my ($title, $tempos) = @{$game{titles}{$song}};
    my $name = sprintf "%02x-%s", $song, $title;
    my $voices = voices();
    write_text("txt/$name", $voices);
    write_midi(($game{plain} ? 'plain' : 'mid') . "/$name.mid", $voices, ref $tempos ? $tempos : [[0, $tempos]]);
  }
  print STDERR "\n";
}

# Address of each voice's commands.  The first byte of an entry has the number of further entries and the channel
sub voices {
  my $at = $game{sounds} + 3 * $song;
  my $old = $game{format} eq 'contra' || $game{format} eq 'tmnt';
  my $more = $old ? byte($at) >> 3 & 3 : byte($at) >> 6;
  my @voices;
  foreach (0 .. $more) {
    my $channel = $old ? byte($at) & 7 : $game{format} eq 'cv2' ? byte($at) & 0x1f : (byte($at) & 0x3f) >> 2;
    $voices[$channel == 5 ? 3 : $channel] = word($at + 1);
    $at += 3;
  }
  return \@voices;
}

# Reads the command at an address, for a voice.  Returns its size, what it is and its values
sub command {
  my ($p, $voice) = @_;
  my $format = $game{format};
  my $marks = $format eq 'cv2' || $format eq 'tmnt';
  my ($c, $n) = (byte($p), byte($p + 1));
  my ($high, $low) = ($c >> 4, $c & 0xf);

  return (1, 'end') if $c == 0xff;
  return (4, 'repeat', $n, word($p + 2)) if $c == 0xfe && (!$marks || $n == 0xff);
  return (2, 'repeat', $n) if $c == 0xfe;
  return (3, 'call', word($p + 1)) if $c == 0xfd;
  if ($high == 0xf) {
    return (2, 'sweep', $n) unless $marks;
    return (1, 'mark') if $c == 0xfb || $c == 0xfc && $format eq 'cv2';
    return (1, 'quieter', $low);
  }
  return (1, 'rest', $low) if $high == 0xc;
  if ($voice == 3) {
    return (1, 'unit', $low) if $high == 0xd;
    return (1, 'drum', $low, $high) unless $format eq 'cv2' && $high == 0xe;
  }
  return (1, 'note', $low, $high) if $high < 0xc;
  if ($high == 0xd) {
    return (2, 'sound', $low, $n) if $voice == 2;
    return (4, 'sound', $low, $n, byte($p + 2), byte($p + 3));
  }

  if ($format eq 'lifeforce') {
    return (1, 'fade') if $low == 7;
    return (1, 'detune') if $low == 8;
    return (1, 'drum', undef, $low) if $low == 9 || $low == 0xa;  # with the next note
    return ($n == 0xff ? 2 : 3, 'vibrato', $n, $n == 0xff ? () : byte($p + 2)) if $low == 0xb;
    return (1, 'octave', 5 - $low);
  }
  if ($format eq 'contra') {
    return (1, 'octave', 4 - $low) if $low < 5;
    return (1, 'detune') if $low == 8;
    return ($n == 0xff ? 2 : 3, 'vibrato', $n, $n == 0xff ? () : byte($p + 2)) if $low == 0xb;
    return (2, 'transpose', $n < 0x80 ? $n : $n - 0x100) if $low == 0xc;
    return (1, 'nothing');
  }
  return (1, 'octave', 5 - $low) if $low < 6;
  return (2, 'unit', $n) if $low == 6;
  return (2, 'envelope', $n) if $low == 7;
  return (2, 'release', $n) if $low == 8;
  return (2, 'duty', $n) if $low == 9;
  return (2, 'transpose', $n & 0x80 ? -($n & ($format eq 'cv2' ? 0xf : 0x7f)) : $n) if $low == 0xa;
  return ($n || $format eq 'cv2' ? 3 : 2, 'bend', $n, $n || $format eq 'cv2' ? byte($p + 2) : ()) if $low == 0xb;
  return (2, 'echo', $n) if $format eq 'tmnt' && $low == 0xc;
  return (4, 'duty and bend', $n, byte($p + 2), byte($p + 3)) if $format eq 'cv2';
  die sprintf "unknown command %02x at %04x\n", $c, $p;
}

# Loudest level in the first frames of a note of a square that starts at a frame
sub level {
  my ($v, $length, $start) = @_;
  if ($game{format} eq 'lifeforce') {
    # A fade lowers the level after 256 frames, and then every 64
    my $faded = defined $v->{fade} && $start >= $v->{fade} + 255 ? int(($start - $v->{fade} - 255) / 64) + 1 : 0;
    return $v->{volume} > $faded ? $v->{volume} - $faded : 0;
  }
  my $level = $v->{volume};
  unless ($v->{envelope} & 0x80) {
    # Contra has a level per frame.  Later games have the frames in the high digit.  If it is 0, they stay as they are, or in cv2 the level does
    my ($p, $frames) = (word($game{envelopes} + 2 * $v->{envelope}), 1);
    $level = 0;
    my $last;
    for (my $frame = 0; $frame < $length; $frame += $frames) {
      my $c = byte($p++);
      $c = byte($p++) while $game{format} ne 'contra' && $c >= 0xfb && $c < 0xfe;
      last if $c >= 0xfe;
      $frames = $c >> 4 || ($game{format} eq 'cv2' ? 256 : $frames) if $game{format} ne 'contra';
      $last = $c & 0xf;
      $level = $last if $last > $level && $frame < 8;
    }
    # This is where the next note starts if its envelope has no levels
    $v->{volume} = $last if $game{format} eq 'cv2' && defined $last;
  }
  return 0 unless $level;
  return $level > $v->{quieter} ? $level - $v->{quieter} : 1;
}

# Plays the song as the driver does, a frame at a time.  Returns the notes of each voice as [frame, length, key or drum, level],
# the addresses of the parts of each voice, and the first and last frame + 1 of the loop, if there is one
sub play {
  my ($starts) = @_;
  my @voices = map { defined $starts->[$_] ? {p => $starts->[$_], wait => 1, passes => 0, count => 0, octave => 0, transpose => 0, quieter => 0,
                                              notes => [], parts => {$starts->[$_] => 1}} : undef } 0 .. 3;
  my $drums = $voices[3] ? $voices[3]{notes} : [];
  my ($frame, $last, %waiting) = (0, 0);
  # Short loops go on until every voice has played its loop twice
  for (; grep { $_ && $_->{passes} < 2 } @voices; $frame++) {
    foreach my $i (0 .. 3) {
      my $v = $voices[$i];
      next if !$v || $v->{ended} || --$v->{wait};
      while (1) {
        my ($size, $what, @args) = command($v->{p}, $i);
        $v->{p} += $size;
        if ($what eq 'end') {
          if ($v->{return}) {
            $v->{p} = delete $v->{return};
            next;
          }
          ($v->{ended}, $v->{passes}) = (1, 2);
          $last = $frame;
          last;
        } elsif ($what eq 'call') {
          $v->{return} = $v->{p};
          $v->{p} = $args[0];
          $v->{parts}{$args[0]} = 1;
        } elsif ($what eq 'mark') {
          $v->{mark} = $v->{p};
        } elsif ($what eq 'repeat') {
          my ($times, $to) = @args;
          if ($times == 0xff) {
            $v->{passes}++;
            push @{$v->{ends}}, $frame;
            die "voice $i of song $song repeats nothing\n" if @{$v->{ends}} > 1000;
          } elsif (++$v->{count} == $times) {
            $v->{count} = 0;
            next;
          }
          $v->{p} = $to || $v->{mark};
          $v->{parts}{$v->{p}} = 1;
        } elsif ($what eq 'sound') {
          @$v{'unit', 'volume', 'envelope'} = ($args[0], $args[1] & 0xf, $args[2]);
          $v->{quieter} = $game{format} eq 'cv2' || $game{format} eq 'tmnt' && !($args[2] & 0x80) ? $v->{volume} : 0;
        } elsif (grep { $what eq $_ } 'unit', 'octave', 'transpose', 'envelope', 'quieter') {
          $v->{$what} = $args[0];
        } elsif ($what eq 'drum' && !defined $args[0]) {
          push @$drums, [$frame, 1, $args[1]];
          $waiting{$i} = $drums->[-1];  # It gets the length of the note
        } elsif ($what eq 'fade') {
          $_->{fade} = $frame + ($_ == $v ? 0 : 1) foreach grep { $_ } @voices;
        } elsif (grep { $what eq $_ } 'note', 'rest', 'drum') {
          my $length = ($args[0] + 1) * $v->{unit};
          $waiting{$i}[1] = $length if $waiting{$i};
          delete $waiting{$i};
          if ($what eq 'drum') {
            push @{$v->{notes}}, [$frame, $length, $args[1]];
          } elsif ($what eq 'note') {
            my $key = 36 + $args[1] + $v->{transpose} + 12 * $v->{octave} - ($i == 2 ? 12 : 0);
            push @{$v->{notes}}, [$frame, $length, $key, $i == 2 ? 9 : level($v, $length, $frame)];  # the triangle has no volume
          }
          $v->{wait} = $length;
          last;
        }
      }
    }
  }
  my ($longest) = sort {$b->[1] <=> $a->[1]} grep { @$_ > 1 } map { $_ && $_->{ends} || [] } @voices;
  # A voice can be a frame or two behind the others, to be heard apart from them
  ($longest) = sort {$a->[1] <=> $b->[1]} grep { @$_ > 1 && $_->[1] > $longest->[1] - 3 } map { $_ && $_->{ends} || [] } @voices if $longest;
  my $end = $longest ? $longest->[1] : $last;
  my @notes = map { $_ ? $_->{notes} : [] } @voices;
  $notes[3] = $drums;
  foreach my $notes (@notes) {
    # A voice that started a frame late has its last note cut to nothing
    @$notes = sort {$a->[0] <=> $b->[0]} grep { $_->[0] < $end - 1 } @$notes;
    foreach my $note (@$notes) {
      $note->[1] = $end - $note->[0] if $note->[0] + $note->[1] > $end;
    }
  }
  return (\@notes, [map { $_ ? $_->{parts} : {} } @voices], $longest ? [2 * $longest->[0] - $longest->[1], $longest->[0]] : []);
}

# Makes one note of those that only shape the sound of another, and returns also the toms, as [frame, length, key].  They are:
#   - notes of up to 2 frames that go on with the pitch before or after, in another volume
#   - a single frame before a longer note, such as its lower octave
#   - runs of up to 2 frames per note, or 3 if chromatic: a slide from the note before or into the one after, or a tom if the triangle falls.
#     Notes get them as [frames from the start, length, semitones at the start, at the end]
sub joined {
  my ($voice, $notes) = @_;
  my (@joined, @result, @toms);
  foreach my $note (@$notes) {
    my $last = $joined[-1];
    if ($last && $last->{key} == $note->[2] && $last->{start} + $last->{length} == $note->[0] && ($last->{tail} < 3 || $note->[1] < 3)) {
      $last->{length} += $note->[1];
      $last->{tail} = $note->[1];
      $last->{level} = $note->[3] if $note->[3] > $last->{level};
    } else {
      push @joined, {start => $note->[0], length => $note->[1], tail => $note->[1], key => $note->[2], level => $note->[3]};
    }
  }
  # Semitones from one note to another that follows it without a rest, if they can be parts of a run
  my $step = sub { my ($from, $to) = @_;
                   return 0 unless $from && $to && $from->{start} + $from->{length} == $to->{start};
                   my $semitones = $to->{key} - $from->{key};
                   my $most = ($from->{length} > 2 && $to->{length} > 2) ? 1 : 3;
                   return abs $semitones <= $most ? $semitones : 0;
                 };
  while (my $note = shift @joined) {
    my @run = $note->{length} < 4 ? $note : ();
    while (@run && @joined && $joined[0]{length} < 4) {
      my $semitones = &$step($run[-1], $joined[0]);
      last if !$semitones || @run > 1 && $semitones * ($run[1]{key} - $run[0]{key}) < 0;
      push @run, shift @joined;
    }
    my $way = @run > 1 ? $run[1]{key} - $run[0]{key} : 0;
    my $before = $result[-1];
    undef $before unless $way && $before && !$before->{slide} && &$step($before, $run[0]) * $way > 0;
    if (@run + ($before ? 1 : 0) > 2) {
      my ($first, $end) = ($before || $run[0], $run[-1]{start} + $run[-1]{length});
      if ($voice == 2 && $first->{key} - $run[-1]{key} > 5) {
        $first = $run[0] if $before && $before->{length} > 12;
        pop @result if $before && $first == $before;
        push @toms, [$first->{start}, $end - $first->{start}, $first->{key}];
      } elsif (!$before && &$step($run[-1], $joined[0]) * $way > 0) {
        my $length = $joined[0]{start} - $run[0]{start};
        $joined[0]{slide} = [0, $length, $run[0]{key} - $joined[0]{key}, 0];
        $joined[0]{start} -= $length;
        $joined[0]{length} += $length;
      } else {
        my $after = $before ? $before->{length} : 0;
        $first->{length} = $end - $first->{start};
        $first->{slide} = [$after, $first->{length} - $after, 0, $run[-1]{key} - $first->{key}];
        push @result, $first unless $before;
      }
      next;
    }
    unshift @joined, @run[1 .. $#run];
    if ($note->{length} == 1 && @joined && $joined[0]{length} > 1 && $joined[0]{start} == $note->{start} + 1) {
      $joined[0]{start}--;
      $joined[0]{length}++;
      $joined[0]{level} = $note->{level} if $note->{level} > $joined[0]{level};
      next;
    }
    push @result, $note;
  }
  return ([map { [@$_{'start', 'length', 'key', 'level', 'slide'}] } @result], \@toms);
}

sub write_midi {
  my ($file, $starts, $tempos) = @_;
  my ($voices, undef, $loop) = play($starts);
  my $ticks = sub { my ($frame) = @_;
                    my $time = 0;
                    foreach my $i (0 .. $#$tempos) {
                      my ($start, $quarter) = @{$tempos->[$i]};
                      last if $start >= $frame;
                      my $end = $i < $#$tempos && $tempos->[$i + 1][0] < $frame ? $tempos->[$i + 1][0] : $frame;
                      $time += ($end - $start) * $PPQ / $quarter;
                    }
                    return int($time + 0.5);
                  };
  my @e = map { [['track_name', 0, $_]] } @VOICES;
  unless ($game{plain}) {
    foreach my $v (0 .. 2) {
      ($voices->[$v], my $toms) = joined($v, $voices->[$v]);
      push @{$e[5]}, ['note', &$ticks($_->[0]), &$ticks($_->[0] + $_->[1]) - &$ticks($_->[0]), 9, CapcomSound::tom($_->[2]), 98] foreach @$toms;
    }
    # A drum of up to 2 frames is meant to sound together with the next one, and twice the same is one hit
    my @drums;
    foreach my $drum (@{$voices->[3]}) {
      my $last = $drums[-1];
      my $together = $last && $last->[1] < 3 && $last->[0] + $last->[1] == $drum->[0];
      @$drum[0, 1] = ($last->[0], $drum->[1] + $last->[1]) if $together;
      pop @drums if $together && $last->[2] == $drum->[2];
      push @drums, $drum;
    }
    $voices->[3] = \@drums;
  }
  foreach my $v (0 .. 3) {
    foreach (@{$voices->[$v]}) {
      my ($frame, $length, $key, $level, $slide) = @$_;
      my $start = &$ticks($frame);
      my $add = sub { my ($track, $channel, $key, $level) = @_;
                      my $velocity = int(127 * sqrt($level / 15) + 0.5);
                      push @{$e[$track]}, ['note', $start, &$ticks($frame + $length) - $start, $channel, $key, $velocity] if $velocity;
                    };
      if ($v == 3) {
        my $drums = $game{drums}{$key} or die sprintf "no drum %x in song %02x\n", $key, $song;
        &$add(3, 9, $drums->[0], 9) if $drums->[0];
        &$add(4, 9, $drums->[1], 12) if $drums->[1];
      } else {
        if ($slide && $level) {
          push @{$e[$v]}, map { ['control_change', 0, $v, @$_] } [101, 0], [100, 0], [6, $BEND_RANGE] unless grep { $_->[0] eq 'control_change' } @{$e[$v]};
          my ($after, $frames, $from, $to) = @$slide;
          push @{$e[$v]}, map { ['pitch_wheel_change', &$ticks($frame + $after + $_), $v,
                                 int(8191 * ($from + ($to - $from) * ($_ + ($to ? 1 : 0)) / $frames) / $BEND_RANGE)] } 0 .. $frames - 1;
          push @{$e[$v]}, ['pitch_wheel_change', &$ticks($frame + $after + $frames), $v, 0];
        }
        &$add($v, $v, $key, $level);
      }
    }
  }
  my @tracks = [map { ['set_tempo', &$ticks($_->[0]), int($_->[1] * 1e6 / 60 + 0.5)] } @$tempos];
  push @{$tracks[0]}, ['marker', &$ticks($loop->[0]), 'loopStart'], ['marker', &$ticks($loop->[1]), 'loopEnd'] if @$loop;
  push @tracks, grep { @$_ > 1 } @e;
  my $opus = MIDI::Opus->new({format => 1, ticks => $PPQ});
  $opus->tracks(map { MIDI::Track->new({events_r => scalar MIDI::Score::score_r_to_events_r($_)}) } @tracks);
  $opus->write_to_file($file);
}

sub write_text {
  my ($file, $starts) = @_;
  open my $out, '>', $file or die "couldn't open $file: $!\n";
  printf $out "Song %02x\n", $song;
  my $parts = (play($starts))[1];
  foreach my $v (grep { defined $starts->[$_] } 0 .. 3) {
    my %seen;
    foreach my $start ($starts->[$v], sort {$a <=> $b} keys %{$parts->[$v]}) {
      next if $seen{$start};
      printf $out "\n%s @ %04x\n", $VOICES[$v], $start;
      for (my $p = $start; !$seen{$p}++; ) {
        my ($size, $what, @args) = command($p, $v);
        my $text = $what eq 'note' ? sprintf('%-3s %d', $NOTES[$args[1]], $args[0] + 1)
                 : $what eq 'rest' ? sprintf('Rest %d', $args[0] + 1)
                 : $what eq 'drum' ? sprintf('Drum %x', $args[1]) . (defined $args[0] ? sprintf ' %d', $args[0] + 1 : '')
                 : $what eq 'octave' ? sprintf('Octave %d', $args[0] + 2 - ($v == 2))
                 : $what eq 'transpose' ? "Transpose $args[0]"
                 : $what eq 'call' ? sprintf('Call %04x', $args[0])
                 : $what eq 'repeat' ? ($args[0] == 0xff ? 'Forever' : "$args[0] times") . (defined $args[1] ? sprintf ' from %04x', $args[1] : '')
                 : join ' ', ucfirst $what, map { sprintf '%02x', $_ } @args;
        printf $out "  %04x  %-12s %s\n", $p, join(' ', map { sprintf '%02x', byte($p + $_) } 0 .. $size - 1), $text;
        last if $what eq 'end' || $what eq 'repeat' && $args[0] == 0xff;
        $p += $size;
      }
    }
  }
  close $out;
}

1;
