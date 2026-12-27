package NspcScore;

# Writes what a score needs and a MIDI file loses, for tools/nspc_scores.py:
# full note lengths, volume at the start and end of notes, and the loop.

use strict;
use JSON::PP;

# $e has the events of each voice in the form of MIDI::Score.  Its notes have the
# full length in ticks, ties included, and the number of the instrument as extra last elements.
# $loop is [first tick, last tick + 1] of the part that repeats, or undef.
sub write_score {
  my ($file, $title, $ticks, $cevents, $e, $loop) = @_;
  my @voices;
  foreach my $v (0 .. $#$e) {
    my ($volume, $program, @notes) = (127, 0);
    my @volumes = grep { $_->[0] eq 'control_change' && $_->[3] == 7 } @{$e->[$v]};
    # volume at a time, with the changes in that tick
    my $level = sub { my ($time) = @_;
                      my ($at) = grep { $_->[1] <= $time } reverse @volumes;
                      return $at ? $at->[4] : 127;
                    };
    foreach my $event (@{$e->[$v]}) {
      $program = $event->[3] if $event->[0] eq 'patch_change';
      next unless $event->[0] eq 'note';
      my (undef, $start, $played, $channel, $pitch, $velocity, $full, $instrument) = @$event;
      my $drum = $channel == 9;
      push @notes, {start => $start + 0, played => $played + 0, full => $full + 0,
                    pitch => $pitch + 0, velocity => $velocity + 0,
                    program => $drum ? undef : $program + 0,
                    instrument => sprintf("%02X", $instrument || 0),
                    levels => [map { $drum ? $velocity + 0 : $velocity * &$level($_) / 127 }
                               $start, $start + ($played > 1 ? $played - 1 : 0)]};
    }
    push @voices, {voice => $v, notes => \@notes} if @notes;
  }
  mkdir "xml";
  open my $out, ">", "xml/$file.json" or die "xml/$file.json: $!";
  print $out JSON::PP->new->canonical->encode(
    {title => $title, ticks => $ticks, loop => $loop, voices => \@voices,
     tempos => [map { [$_->[1] + 0, 60_000_000 / $_->[2]] }
                grep { $_->[0] eq 'set_tempo' } @$cevents]});
  close $out;
}

1;
