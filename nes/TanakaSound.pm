package TanakaSound;
#
# Reads songs of the sound driver in Nintendo's Tetris and Dr. Mario (music by Hirokazu Tanaka) and writes txt/ and mid/ files.
# Checked against the driver: docs/nes-driver-check.md
#
# A song has a transposition, a table of note lengths and four voices.  A voice is a list of patterns: address 0 ends the song,
# FFxx is followed by the list to go on with.  In a pattern:
#   00       end of the pattern
#   9C n     transposition, for all voices: 2 per semitone, down if bit 7 is set
#   9E n     table of note lengths, for all voices
#   9F a b   sound: a has the envelope (low 5 bits) and the vibrato, b the duty cycle and volume
#   Bn       length of the notes from here on
#   Cn-FE    start of a part that is played n times (low 6 bits), up to FF
#   others   a note, 2 per semitone.  02 is a rest

use strict;
use MIDI;
use Exporter 'import';
our @EXPORT = ('extract');

my $PPQ = 480;
my @VOICES = ('Square 1', 'Square 2', 'Triangle', 'Noise', 'Samples');
my @NOTES = ('C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B');

our $song;
my $data;

sub byte { return unpack 'C', substr $data, $_[0] - 0x8000, 1; }
sub word { return unpack 'v', substr $data, $_[0] - 0x8000, 2; }

# extract(data => the 32 KB at $8000, index => table of the offset of each song's header, headers => address of the headers,
#         durations => tables of note lengths, envelopes => table of their addresses, titles => {song number => title},
#         noise => \&function, sample => \&function if there are samples)
# Song numbers are those the game asks for, from 1.  noise and sample give the GM drum for the byte of the note, or undef.
sub extract {
  my (%game) = @_;
  $data = $game{data};
  foreach $song (sort {$a <=> $b} keys %{$game{titles}}) {
    printf STDERR "%02x ", $song;
    my $name = sprintf "%02x-%s", $song, $game{titles}{$song};
    my $header = $game{headers} + byte($game{index} + $song - 1);
    write_text("txt/$name", $header, \%game);
    write_midi("mid/$name.mid", $header, \%game);
  }
  print STDERR "\n";
}

# Plays the song as the driver does, a frame at a time.  Returns the notes of each voice as [frame, length, byte, transposition,
# envelope, volume], the changes of the length table as [frame, frames per quarter note], the patterns of each voice,
# and the first and last frame + 1 of the loop, if there is one
sub play {
  my ($header, $game) = @_;
  my ($transpose, $lengths) = (byte($header), byte($header + 1));
  my $quarter = sub { return byte($game->{durations} + $lengths + 2); };
  my @tempos = [0, &$quarter];
  my @voices = map { my $list = word($header + 2 + 2 * $_);
                     $list >= 0xff00 ? undef : {list => $list, at => 0, p => word($list), wait => 1, passes => 0,
                                                sound => [0, 0], notes => [],
                                                patterns => {word($list) => 1}} } 0 .. 3;
  my ($frame, $ended);
  FRAME: for ($frame = 0; ; $frame++) {
    # Short loops go on until every voice has played its loop twice
    last unless grep { $_ && $_->{passes} < 2 } @voices;
    foreach my $v (grep { $_ } @voices) {
      next if --$v->{wait};
      while (1) {
        my $c = byte($v->{p}++);
        if ($c == 0) {
          $v->{at} += 2;
          my $next = word($v->{list} + $v->{at});
          if ($next < 0x100) {
            $ended = 1;
            last FRAME;
          }
          if ($next >= 0xff00) {
            $v->{list} = word($v->{list} + $v->{at} + 2);
            $v->{at} = 0;
            $v->{passes}++;
            push @{$v->{ends}}, $frame;
            $next = word($v->{list});
          }
          $v->{p} = $next;
          $v->{patterns}{$next} = 1;
        } elsif ($c == 0x9f) {
          $v->{sound} = [byte($v->{p}), byte($v->{p} + 1)];
          $v->{p} += 2;
        } elsif ($c == 0x9e) {
          $lengths = byte($v->{p}++);
          push @tempos, [$frame, &$quarter];
        } elsif ($c == 0x9c) {
          $transpose = byte($v->{p}++);
        } elsif ($c == 0xff) {
          $v->{p} = $v->{repeat} if $v->{times} && $v->{times}--;
        } elsif ($c >= 0xc0) {
          $v->{times} = ($c & 0x3f) - 1;
          $v->{repeat} = $v->{p};
        } else {
          if (($c & 0xb0) == 0xb0) {
            $v->{length} = byte($game->{durations} + $lengths + ($c & 0xf));
            $c = byte($v->{p}++);
          }
          push @{$v->{notes}}, [$frame, $v->{length}, $c, $transpose, @{$v->{sound}}];
          $v->{wait} = $v->{length};
          last;
        }
      }
    }
  }
  # A loop ends when the last voice starts over
  $frame-- unless $ended;
  foreach my $v (grep { $_ } @voices) {
    @{$v->{notes}} = grep { $_->[0] < $frame } @{$v->{notes}};
    foreach my $note (@{$v->{notes}}) {
      $note->[1] = $frame - $note->[0] if $note->[0] + $note->[1] > $frame;
    }
  }
  my @loop;
  my ($longest) = sort {$b->[1] <=> $a->[1]} grep { @$_ > 1 } map { $_ && $_->{ends} || [] } @voices;
  @loop = (2 * $longest->[0] - $longest->[1], $longest->[0]) if $longest && !$ended;
  return ([map { $_ ? $_->{notes} : [] } @voices], \@tempos, [map { $_ ? $_->{patterns} : {} } @voices], \@loop);
}

# MIDI key of a note of a square
sub key {
  my ($note, $transpose) = @_;
  $note += $transpose & 0x80 ? -($transpose & 0x7f) - 1 : $transpose;
  return $note ? 34 + $note / 2 : 33;  # 00 is A1, 02 a rest and 04 C2
}

# Loudest level in the first frames of a note.  Envelopes have a level per frame, high digit first
sub level {
  my ($game, $envelope, $volume) = @_;
  $envelope &= 0x1f;
  return $volume & 0x10 ? $volume & 0xf : 15 unless $envelope;
  my $at = word($game->{envelopes} + 2 * ($envelope - 1));
  my $level = 0;
  foreach my $c (map { byte($at + $_) } 0 .. 3) {
    last if $c == 0xff || $c == 0xf0;
    foreach ($c >> 4, $c & 0xf) {
      $level = $_ if $_ > $level;
    }
  }
  return $level;
}

sub write_midi {
  my ($file, $header, $game) = @_;
  my ($voices, $tempos, undef, $loop) = play($header, $game);

  # Ticks from frames.  A quarter note is entry 2 of the table of lengths
  my %tempo = map { @$_ } @$tempos;
  my @tempos = map { [$_, $tempo{$_}] } sort {$a <=> $b} keys %tempo;
  my $ticks = sub { my ($frame) = @_;
                    my $time = 0;
                    foreach my $i (0 .. $#tempos) {
                      my ($start, $quarter) = @{$tempos[$i]};
                      last if $start >= $frame;
                      my $end = $i < $#tempos && $tempos[$i + 1][0] < $frame ? $tempos[$i + 1][0] : $frame;
                      $time += ($end - $start) * $PPQ / $quarter;
                    }
                    return int($time + 0.5);
                  };
  my @e = map { [['track_name', 0, $_]] } @VOICES;
  foreach my $v (0 .. 3) {
    foreach (@{$voices->[$v]}) {
      my ($frame, $length, $c, $transpose, $envelope, $volume) = @$_;
      my $start = &$ticks($frame);
      my $add = sub { my ($track, $channel, $key, $level) = @_;
                      my $velocity = int(127 * sqrt($level / 15) + 0.5);
                      push @{$e[$track]}, ['note', $start, &$ticks($frame + $length) - $start, $channel, $key, $velocity] if $velocity;
                    };
      if ($v == 3) {
        my ($noise, $sample) = ($game->{noise}->($c), $game->{sample} && $game->{sample}->($c));
        &$add(3, 9, $noise, 9) if $noise;
        &$add(4, 9, $sample, 12) if $sample;
      } elsif ($c != 2) {
        # The triangle has no volume
        &$add($v, $v, key($c, $transpose) - ($v == 2 ? 12 : 0), $v == 2 ? 9 : level($game, $envelope, $volume));
      }
    }
  }
  my @tracks = [map { ['set_tempo', &$ticks($_->[0]), int($_->[1] * 1e6 / 60 + 0.5)] } @tempos];
  push @{$tracks[0]}, ['marker', &$ticks($loop->[0]), 'loopStart'], ['marker', &$ticks($loop->[1]), 'loopEnd'] if @$loop;
  push @tracks, grep { @$_ > 1 } @e;
  my $opus = MIDI::Opus->new({format => 1, ticks => $PPQ});
  $opus->tracks(map { MIDI::Track->new({events_r => scalar MIDI::Score::score_r_to_events_r($_)}) } @tracks);
  $opus->write_to_file($file);
}

# Name of a note without the transposition
sub note_name {
  my ($c, $voice) = @_;
  return 'Noise' if $voice == 3;
  return 'Rest' if $c == 2;
  my $key = key($c, 0) - ($voice == 2 ? 12 : 0);
  return $NOTES[$key % 12] . (int($key / 12) - 1);
}

sub write_text {
  my ($file, $header, $game) = @_;
  open my $out, '>', $file or die "couldn't open $file: $!\n";
  printf $out "Song %02x @ %04x: transposition %02x, note lengths %02x\n", $song, $header, byte($header), byte($header + 1);
  my %patterns;  # those that are played, with their voice.  The lists of the other voices may go on after the end of the song
  my $played = (play($header, $game))[2];
  foreach my $v (0 .. 3) {
    my $at = word($header + 2 + 2 * $v);
    next if $at >= 0xff00;
    printf $out "\n%s @ %04x:", $VOICES[$v], $at;
    my %seen;
    while (!$seen{$at}++) {
      my $pattern = word($at);
      if ($pattern < 0x100) {
        print $out ' end of the song';
        last;
      } elsif ($pattern < 0xff00 && !$played->[$v]{$pattern}) {
        print $out ' (not reached)';
        last;
      } elsif ($pattern >= 0xff00) {
        $at = word($at + 2);
        printf $out ' repeat from %04x', $at;
      } else {
        printf $out ' %04x', $pattern;
        $patterns{$pattern} = $v;
        $at += 2;
      }
    }
    print $out "\n";
  }
  foreach my $start (sort {$a <=> $b} keys %patterns) {
    printf $out "\nPattern %04x (%s)\n", $start, $VOICES[$patterns{$start}];
    for (my $p = $start; ; ) {
      my $c = byte($p);
      my $size = $c == 0x9f ? 3 : $c == 0x9e || $c == 0x9c ? 2 : 1;
      my @op = map { byte($p + $_) } 1 .. $size - 1;
      my $what = $c == 0 ? 'End' : $c == 0x9f ? sprintf('Sound %02x, volume %02x', @op) : $c == 0x9e ? sprintf('Note lengths %02x', @op)
               : $c == 0x9c ? sprintf('Transpose %02x', @op) : $c == 0xff ? 'Repeat' : $c >= 0xc0 ? sprintf('Times %d', $c & 0x3f)
               : ($c & 0xb0) == 0xb0 ? sprintf('Length %x', $c & 0xf) : note_name($c, $patterns{$start});
      printf $out "  %04x  %-9s %s\n", $p, join(' ', map { sprintf '%02x', $_ } $c, @op), $what;
      last unless $c;
      $p += $size;
      # The byte after a length is always a note
      if (($c & 0xb0) == 0xb0 && $c < 0xc0) {
        $c = byte($p);
        printf $out "  %04x  %02x        %s\n", $p++, $c, note_name($c, $patterns{$start});
      }
    }
  }
  close $out;
}

1;
