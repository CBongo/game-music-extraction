#!/usr/bin/perl
#
# wizwarrmid.pl - wizwarr.nes to midi generator
# chris bongaarts 15 may 2023
#

use MIDI;

$fname = "wizwarr.nes";

# by song number: title, and driver ticks per quarter note (from the note lengths).
# titles are from OC ReMix's list, for songs whose place in the game is known
%songs = (
  0x86 => ['Title', 32],
  0x8e => ['Woods of Elrond', 24],
  0x96 => ['Inside the Trees', 24],
  0x9e => ['', 12],
  0xa6 => ['Life Force Drains', 32],
  0xae => ['Register Your Initials', 12],
  0xb6 => ['', 24],
  0xbe => ['', 36, 6, 3],  # 6/8
  0xc6 => ['', 24],
  0xce => ['', 20],
  0xd6 => [],  # silence
  0xde => ['', 32],
  0xe6 => ['Potion', 40],
  0xee => ['', 24],
  0xf6 => ['', 24],
  0xfe => ['', 32],
);

@notenametbl = qw( C C# D D# E F F# G G# A A# B );

open NES, "< $fname" or die "couldn't open $fname: $!\n";
binmode NES;

read NES, $buf, 0x10;  # read iNES header
($format, $PRGsize, $CHRsize, $flags1, $flags2, $flags3)
    = unpack "a4C4xxC", $buf;
$mapper = ($flags1 & 0xf0 >> 4) | ($flags2 & 0xf0);

read NES, $buf, 16384 * $PRGsize;  # read in PRG ROM.  skip CHR ROM...
close NES;

#printf "Format: %s\n", $format;
#printf "PRG size: %d (\$%x)\n", $PRGsize, $PRGsize * 16384;
#printf "CHR size: %d (\$%x)\n", $CHRsize, $CHRsize * 8192;
#printf "ROM Control 1/2: %02x %02x\n", $flags1, $flags2;
#printf " Mapper: %02x\n", $mapper;
#printf " Mirroring: %s\n", ($flags1 & 1) ? "Vertical" : "Horizontal";

# finally, a place for a closure.  lisp class was fun AND useful.
my $readsong = sub { my ($format, $start, $len) = @_;
                     return unpack $format,
                       substr($buf, $start - 0x8000, $len);
                   };
 
@track_offsets = &$readsong("v*", 0xec6f, 0x80);
@periodtbl = &$readsong("v*", 0xefd9, 0x100);

for (my $song=0; $song < 0x10; $song++) {
  $sbase = $song * 8 + 0x86;
  my ($title, $quarter, @timesig) = @{$songs{$sbase}};
  next unless $quarter;
  my $name = sprintf("%02x", $sbase) . ($title && "-$title");

  open TXT, "> txt/$name.txt" or die "open failed for output: $!\n";
  select TXT;

  my @tracknames = ('Square 1', 'Square 2', 'Triangle', 'Noise');
  my $opus = new MIDI::Opus ({'format' => 1, 'ticks' => $quarter});
  my $ctrack = new MIDI::Track;
  push @{$opus->tracks_r}, $ctrack;
  my @cevents;
  push @cevents, ['time_signature', 0, @timesig, 24, 8] if @timesig;

  # once through each voice for the text and its length
  my @voices = @track_offsets[$song * 4 .. $song * 4 + 3];
  my ($songtime, $loopstart) = (0);
  print "Song $name:\n";
  for (my $v = 0; $v < 4; $v++) {
    printf "  %-10s %04x\n", "$tracknames[$v]:", $voices[$v];
    my @e;
    my ($time, $loop) = &parse_track($voices[$v], $v, \@e, []);
    ($songtime, $loopstart) = ($time, $loop) if @e && $time > $songtime;
  }
  close TXT;

  # then for the notes, with short loops going on until the longest is done
  my $sink;
  open TXT, ">", \$sink;
  my (@tracks, @tempos);
  for (my $v = 0; $v < 4; $v++) {
    my @e;
    &parse_track($voices[$v], $v, \@e, \@tempos, $songtime);
    next unless @e;
    if ($v == 3) {
      my %periods = map {$_->[6] => 1} @e;
      $_->[4] = &drum($_->[6], $_->[7], keys %periods > 1) for @e;
    }
    $#$_ = 5 for @e;
    push @tracks, [['track_name', 0, $tracknames[$v]],
                   ['control_change', 0, $v == 3 ? 9 : $v, 0, 0], # bank 0
                   @e];
  }
  close TXT;
  select STDOUT;

  # the driver works every $tempo frames of 1/60 sec
  unshift @tempos, [0, 1] unless @tempos && $tempos[0][0] == 0;
  push @cevents, map {['set_tempo', $_->[0], int(1_000_000 * $quarter * $_->[1] / 60)]} @tempos;

  push @cevents, ['marker', $loopstart, 'loopStart'], ['marker', $songtime, 'loopEnd'] if defined $loopstart;

  for my $e (\@cevents, @tracks) {
    my $track = $e == \@cevents ? $ctrack : new MIDI::Track;
    $track->events_r(MIDI::Score::score_r_to_events_r($e));
    push @{$opus->tracks_r}, $track unless $track == $ctrack;
  }
  $opus->write_to_file("mid/$name.mid");
}
exit;

# GM drum for a noise.  both periods are high.  the lower one in be is on the
# second beat of each bar, so snare.  otherwise hi-hat, open if it fades slowly
sub drum {
  my ($period, $volreg, $mixed) = @_;
  return 38 if $mixed && $period > 0;
  return ($volreg & 0xf) > 1 ? 46 : 42;
}

# add a voice's notes to @$e, and its [tick, frames per tick] to @$tempos.
# stops at the end or endless loop, or after $until ticks if given.  returns the time, and where the loop starts
sub parse_track {
  my ($addr, $v, $e, $tempos, $until) = @_;
  my $done = 0;
  my $curdur = -1; # 0x7e0,X
  my $repeats = 0; # 0x7a2,X
  my $repaddr = 0; # 0x7a0,X
  my $totaltime = 0;
  my $last;        # note that sounds now
  my %seen;        # first time at each address
  my $loopstart;

  my ($initvol, $initsw, $inithi) = &$readsong("C3", $addr, 3);
  &print_addr_ops($addr, $initvol, $initsw, $inithi);
  $addr +=3;
  printf "Init regs VOL=%02x SWEEP=%02x HI=%02x\n", $initvol, $initsw, $inithi;
  my $volreg = $initvol;

  my $vbase = $addr;
  for (my $p = $addr; !$done && !($until && $totaltime >= $until); ) {
    $seen{$p} = $totaltime unless exists $seen{$p};
    my $vcmd = &$readsong("C", $p, 1);
    my (@ops) = ($vcmd);
    my $p1 = $p;  # initial p for line label

    if ($vcmd >= 0x80) {
      #note/rest
      my $dur = $curdur;
      $vcmd &= 0x7f;
      if ($dur < 0) {
	  $dur = &$readsong("C", ++$p, 1);
	  push @ops, $dur;
      }
      &print_addr_ops($p1, @ops);
      $dur ||= 256;  # the driver counts down before it looks for 0
      my $len = $until && $totaltime + $dur > $until ? $until - $totaltime : $dur;
      if ($vcmd) {
	  my $mnote = $vcmd + ($v == 2 ? 23 : 35);  # triangle sounds an octave lower
	  my $period = $periodtbl[$vcmd] & 0xf;     # of a noise
	  print $v == 3 ? "Noise $period" : "Note " . $notenametbl[$mnote % 12] . (int($mnote / 12) - 1), " dur $dur\n";
	  # without bit 4 the sound chip fades the note itself, from full volume.  the triangle has no volume
	  my $level = $v == 2 ? 9 : $volreg & 0x10 ? $volreg & 0xf : 15;
	  $last = undef;
	  if ($level) {
	    $last = ['note', $totaltime, $len, $v == 3 ? 9 : $v, $mnote, int(127 * sqrt($level / 15) + 0.5), $period, $volreg];
	    push @{$e}, $last;
	  }
      } else {  # vcmd = 0
	  # the driver leaves the sound alone, so a note without fade or length limit goes on
	  my $held = $last && ($v == 2 ? $volreg & 0x80 : ($volreg & 0x30) == 0x30);
	  print $held ? "Hold" : "Rest", " dur $dur\n";
	  $last->[2] += $len if $held;
      }
      $p++;
      $totaltime += $dur;
    } elsif ($vcmd < 0x10) {
      # vcmd
      if ($vcmd == 0) {
	 # halt
	 &print_addr_ops($p1, @ops);
	 print "Halt\n";
	 last;
      } elsif ($vcmd == 1) {
	 # goto
	 my ($lo, $hi) = &$readsong("C2", ++$p, 2);
	 push @ops, $lo, $hi;
	 &print_addr_ops($p1, @ops);
	 printf "Goto %04x\n", $hi * 256 + $lo;
	 $p = $hi * 256 + $lo;
	 $vbase = $p;
	 $done = 1 unless $until;
	 $loopstart = $seen{$p} || 0;  # some go back to a command before the first note
     } elsif ($vcmd == 2) {
	 # sfx only - clear flag bit 1
	 &print_addr_ops($p++, @ops);
     } elsif ($vcmd == 3) {
	 # save offset and continue?
	 &print_addr_ops($p++, @ops);
     } elsif ($vcmd == 4) {
	 # set vol, sweep, hi direct
	 my ($vol, $sw, $hi) = &$readsong("C3", ++$p, 3);
	 push @ops, $vol, $sw, $hi;
	 &print_addr_ops($p1, @ops);
	 $p += 3;
	 printf "Set VOL %02x SWEEP %02x HI %02x\n", $vol, $sw, $hi;
	 $volreg = $vol;
     } elsif ($vcmd == 5) {
	 # gosub
	 $repeats = &$readsong("C", ++$p, 1);
         $repaddr = $p + 3;
	 my ($lo, $hi) = &$readsong("C2", ++$p, 2);
	 push @ops, $repeats, $lo, $hi;
	 &print_addr_ops($p1, @ops);
	 printf "Gosub/repeat %d times at %04x (return %04x)\n",
	   $repeats, $hi * 256 + $lo, $repaddr;
	 $p = $hi * 256 + $lo;
	 $vbase = $p;
      } elsif ($vcmd == 6) {
	 # return/repeat
	 &print_addr_ops($p, @ops);
         printf "Return/repeat, count = %d\n", --$repeats;
	 if ($repeats == 0) {
           $p = $repaddr;
	   $vbase = $p;
	 } else {
           $p = $vbase; # y=0 - back to beginning of block
	 }
      } elsif ($vcmd == 7) {
	 # set fixed duration
	 $curdur = &$readsong("C", ++$p, 1);
	 push @ops, $curdur;
	 &print_addr_ops($p1, @ops);
	 printf "Set duration %d\n", $curdur;
	 $p++;
      } elsif ($vcmd == 8) {
	 # set inline dur/sfx mode
	 &print_addr_ops($p++, @ops);
	 print "Set inline dur/sfx mode\n";
	 $curdur = -1;
      } elsif ($vcmd == 9) {
	 # set tempo
	 my $tempo = &$readsong("C", ++$p, 1);
	 push @ops, $tempo;
	 &print_addr_ops($p1, @ops);
	 printf "Set tempo %d\n", $tempo;
	 push @{$tempos}, [$totaltime, $tempo];
	 $p++;
      } elsif ($vcmd == 10) {
	 # set vol reg
	 my $vol = &$readsong("C", ++$p, 1);
	 push @ops, $vol;
	 &print_addr_ops($p1, @ops);
	 printf "Set VOL reg to %02x\n", $vol;
	 $volreg = $vol;
	 $p++;
      } else {
	 # pointer would run off end of table, good luck...
	 &print_addr_ops($p, @ops);
	 print "???? UNKNOWN OPCODE ????\n";
	 last;  # better just give up here
      }
    } else {
      # direct freq - should be sfx only
      my $vol = ($vcmd & 0xf0) >> 4;
      my $hi = &$readsong("C", ++$p, 1);
      my $lo = &$readsong("C", ++$p, 1);
      push @ops, $hi, $lo;
      &print_addr_ops($p1, @ops);
      printf "Direct freq %03x vol %d\n", $hi * 256 + $lo, $vol;
      $p++;
    }
  }
  print "\n";
  return ($totaltime, $loopstart);
}

sub print_addr_ops {
  my $addr = shift;
  my (@ops) = @_;

  printf "  %04x: " . join(" ", ("%02x") x scalar(@ops))
                    . join(" ", ("  ")   x (4-scalar(@ops)))
		    . "  ",
             $addr, @ops;
}

