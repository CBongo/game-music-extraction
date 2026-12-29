#!/usr/bin/perl
#
# ACS2MIDI - convert Adventure Construction Set code to MIDI format
# Christopher Bongaarts - 3 June 2002
#
# (after a long, hard-fought battle of reverse engineering
# lasting about a decade...)
#

# Checked against the game's own code with tools/c64_driver_check.py (gme-cq9.20).
# Songs 00 to 0C are sound effects without notes, and give no file.

use MIDI;

$infilename = "ACS1/M.PRG";

@songtitles = ('Skitter Down', 'Woop Woop', 'Blastoff', 'Blip', 'Razz',
	       'Tap', 'Kabloom', 'Blowie', 'Kablowie', 'Tweeter',
	       'Skitter Up', 'Zoop Zoop', 'Dusk', 'Endless Fantasy',
	       'Endless Spy-Mystery', 'Endless Sci-Fi', 'Endless Suite',
	       '1 Voice Fugue', '2 Voice Fugue', '3 Voice Fugue',
	       'Fugue Finale', 'Fanfare', 'Heroic Theme', 'Departure',
	       'Travelling', 'Battle', 'Death Blow', 'Dirge', 'Return',
	       'Closing');

if (@ARGV) {
  foreach (@ARGV) {
    $dosong[hex $_] = 1;
  }
} else {
  @dosong = (1) x 0x1e;
}

open M, "< $infilename" or die;
binmode M;
read M, $buf, 0x10000;
close M;

my ($loadaddr) = unpack "v", $buf;
my $code = substr $buf, 2;

# decrypt music code
substr($code, (0x8009-$loadaddr), 2) = pack "v", 0x444c;

for ($p = 0x8009; $p < 0x8dbb; $p += 2) {
  my $w1 = unpack "v", substr $code, ($p-$loadaddr), 2;
  my $w2 = unpack "v", substr $code, ($p-$loadaddr)+2, 2;
  my $xw = $w1 ^ $w2;
  substr($code, ($p-$loadaddr)+2, 2) = pack "v", $xw;
}

@songaddrs = unpack "v*", substr $code, (0x81e7 - $loadaddr), 2 * 0x1e;

for ($song = 0; $song < 0x1e; $song++) {
  next unless $dosong[$song];
  print STDERR "\n" if ++$numdone % 16 == 0;
  printf STDERR " %02x", $song;
	
  
  my $opus = new MIDI::Opus ({'format' => 1, 'ticks' => 48});
  my $ctrack = new MIDI::Track;
  push @{$opus->tracks_r}, $ctrack;
  my $cevents = [];
  
  my $totaltime = 0;
  my $volume = 80;

  my @dur;
  my @durpct;
  my @state;
  @held = @offtime = ();  # each voice's sounding note, and when its gate goes off

  # shorthand array to access track events
  @e = ();
  for ($v = 0; $v < 3; $v++) {
    @{$e[$v]} = [];
    push @{$e[$v]}, ['track_name', 0, "Voice $v"];
    push @{$e[$v]}, ['control_change', 0, $v, 0, 0]; # bank 0
    #push @{$e[$v]}, ['patch_change', 0, $v, $patchmap[0]];
  }
  
  my $p = $songaddrs[$song];
  my $nextevent = 1;
  while (1) {
    last if $p > 0x8ddf;  # emergency brake
    my ($cmd, $op1, $op2, $op3) = unpack "C*", substr $code, $p-$loadaddr, 4;
    #printf "p=%04x  cmd=%02x op1=%02x\n", $p, $cmd, $op1;
    $p++;
    if ($cmd & 0x80) {
      # note
      $p++;
      my $mnote = ($cmd & 0x7f) + 12;
      my $v = $op1 & 3;
      my $dur = (($op1 >> 2) & 0xf);
      my $no_release = $op1 & 0x40;
      my $cmds_done = $op1 & 0x80;
      # the gate goes off a step before the end. A length of 0 or 1 never
      # gets there, so the note goes on until the voice's next one
      my $gatedur = $no_release ? 255 : $dur > 0 ? $dur - 1 : 0;
      $dur *= 12;
      #printf "  NOTE dur=%02x gate=%02x\n", $dur, $gatedur;
      if (!$held[$v] || $offtime[$v] && $offtime[$v] <= $totaltime
          || $held[$v]->[4] != $mnote) {
        end_note($v, $totaltime);
        $held[$v] = ['note', $totaltime, 0, $v, $mnote, $volume];
        push @{$e[$v]}, $held[$v];
      }
      $offtime[$v] = $gatedur && $totaltime + $gatedur * 12;
      $nextevent = $dur;
      $cmds_done ? next : redo;
    } elsif ($cmd == 0x66) {
      # volume
      $volume = ($op1 & 0xf) << 3;
      #printf "  VOLUME=%02x\n", $volume;
      $p++;
      redo;
    } elsif ($cmd == 0x1d) {
      # tempo
      #printf "  TEMPO=%02x\n", $op1;
      $p++;
      push @{$cevents},
                  ['set_tempo', $totaltime, int(($op1 + 1) * 1000000 / 15)];
      redo;
    } elsif ($cmd == 0x01) {
      #printf "  NEXTEV=%02x\n", $op1 * 12;
      $p++;
      $nextevent = $op1 * 12;
      next;
    } elsif ($cmd == 0x03) {
      # terminate song
      last;
    } elsif ($cmd == 0x13) {
      # go to nice termination routine if $8242 <> 0
      #printf "  TERM_IF_8242 8242=%02x\n", $state[8];
      if ($state[8]) {
        foreach (0..2) {
          $offtime[$_] = $totaltime + $state[8] * 12
            unless $offtime[$_] && $offtime[$_] <= $totaltime;
        }
        $p = 0x8276;
      }
      redo;
    } elsif ($cmd == 0x0f) {
      # nice termination routine
      $p = 0x8276;
      redo;
    } elsif ($cmd == 0x07) {
      # reset SID and state
      end_note($_, $totaltime) foreach (0..2);
      @state = ();
      redo;
    } elsif ($cmd == 0x0b) {
      # repeat/goto
      # HACK: don't repeat "endless" themes
      last if $p == 0x878b + 1;  # fantasy
      last if $p == 0x8cf2 + 1;  # suite, spy/mystery
      last if $p == 0x8860 + 1;  # scifi
      $p += 3;
      if (--$state[$op1]) {
      	$p = $op2 + $op3 * 0x100;
      }
      #printf "  REPEAT  state=%02x newp=%04x\n", $state[$op1], $p;
      redo;
    } else {
      my $reg = ($cmd >> 2) & 0x1f;
      if (($cmd & 3) == 0) {
      	#printf "  SHADOW.b %04x=%02x\n", 0xd400 + $reg, $op1;
      	$p++;
      	# control register without the gate bit
      	end_note(int($reg / 7), $totaltime) if $reg % 7 == 4 && !($op1 & 1);
      }
      if (($cmd & 3) == 2) {
      	if ($reg >= 0x17) {
      	  #printf "  SHADOW.h %04x=%02x\n", 0xd417 + int(($reg - 0x17) / 2), $op1;
      	  $p++;
      	} else {
      	  #printf "  SHADOW.w %04x=%04x\n", 0xd400 + $reg, $op1 + $op2 * 0x100;
      	  $p += 2;
      	}
      }
      if (($cmd & 3) == 1) {
      	#printf "  STATE %04x=%02x\n", 0x823a + $reg, $op1;
      	$p++;
      	$state[($cmd >> 2) & 0x1f] = $op1;
      }
      redo;
    }
  } continue {
    $totaltime += $nextevent;
  }
  
  end_note($_, $totaltime) foreach (0..2);
  unless (grep { $_->[0] eq 'note' } map { @$_ } @e) {
    # made with direct writes to the SID
    print STDERR " (sound effect, no notes)";
    next;
  }

  $ctrack->events_r(MIDI::Score::score_r_to_events_r($cevents));
  for ($v = 0; $v < 3; $v++) {
    push @{$opus->tracks_r},
        new MIDI::Track ({'events_r'
                            => MIDI::Score::score_r_to_events_r($e[$v])});
  }
  #$opus->dump({dump_tracks => 1});
  $opus->write_to_file(sprintf "mid/%02X - %s.mid",
  			 $song, $songtitles[$song]);
}

print STDERR "\n";

# end the note of voice $v at time $t, or earlier if its gate went off
sub end_note {
  my ($v, $t) = @_;
  my $ev = $held[$v] or return;
  $t = $offtime[$v] if $offtime[$v] && $offtime[$v] < $t;
  $ev->[2] = $t - $ev->[1];
  # another note in the same step has replaced it
  @{$e[$v]} = grep { $_ != $ev } @{$e[$v]} unless $ev->[2];
  $held[$v] = undef;
}
