package CapcomSound;
#
# Reads songs of the sound driver in Capcom's NES games (Mega Man, Mega Man 2, Bionic Commando, Legendary Wings) and writes txt/ and mid/ files.
# Started as mm2mid.pl by chris bongaarts, 1 April 2002.  Checked against the driver: docs/nes-driver-check.md
#

use MIDI;
use Exporter 'import';
our @EXPORT = ('extract');

our ($buf, @songptrs, @durtbl, @dotdurtbl, $cursong, $v, $opcount);

# extract(data => 16 KB at $8000, songs => address of the song table, durations => address of the table of note lengths,
#         titles => [title of each song, undef to skip it], melodic => {song number => {key => key}}, noise => \&function)
# noise gives the GM drum for the period, volume (low 5 bits of the register) and two fade operands of a noise note.
# Triangle notes whose period grows by 14 or more per frame are toms.  In the songs in melodic they are the tune,
# and get General MIDI's melodic tom.  That sounds lower than its key, so melodic gives the key for each start.
sub extract {
  my (%game) = @_;
  $buf = $game{data};
  @songptrs  = unpack "v*", substr $buf, $game{songs} - 0x8000, 2 * @{$game{titles}};
  @durtbl    = unpack "C*", substr $buf, $game{durations} - 0x8000, 8;
  @dotdurtbl = unpack "C*", substr $buf, $game{durations} - 0x8000 + 8, 8;

  # finally, a place for a closure.  lisp class was fun AND useful.
  my $readsong = sub { my ($format, $start, $len) = @_;
                       return unpack $format,
                         substr($buf, $start - 0x8000, $len);
                     };

  for ($cursong = 0; $cursong < @songptrs; $cursong++) {
    next unless defined $game{titles}[$cursong];
    print STDERR "\n" if $cursong % 0x10 == 0x0 && $cursong > 0;
    printf STDERR "%02x ", $cursong;
    my $songaddr = $songptrs[$cursong];
    
    my ($flag, $sq1addr, $sq2addr, $triaddr, $noiseaddr, $digaddr)
      = unpack "Cv5", substr $buf, $songaddr - 0x8000, 5 * 2 + 1;

    open OUT, sprintf "> txt/%02x-%s", $cursong, $game{titles}[$cursong];
    printf OUT "Song %02x @ %04x: ", $cursong, $songaddr;
    printf OUT "flag %02x  sq1 %04x sq2 %04x tri %04x noi %04x dig %04x\n",
      $flag, $sq1addr, $sq2addr, $triaddr, $noiseaddr, $digaddr;
    &do_voice_txt('Square 1', $sq1addr, $sq2addr || $triaddr || $noiseaddr);
    &do_voice_txt('Square 2', $sq2addr, $triaddr || $noiseaddr);
    &do_voice_txt('Triangle', $triaddr, $noiseaddr);
    &do_voice_txt('Noise',    $noiseaddr, 0);
    close OUT;
    
    my $opus = new MIDI::Opus ({'format' => 1, 'ticks' => 96});
    my $ctrack = new MIDI::Track;
    push @{$opus->tracks_r}, $ctrack;
    my $cevents = [];
    
    # shorthand array to access track events
    my @e;
    my @vaddr = ($sq1addr, $sq2addr, $triaddr, $noiseaddr);
    my @tracknames = ('Square 1', 'Square 2', 'Triangle', 'Noise', 'Toms');
    
    for ($v = 0; $v < 4; $v++) {
      @{$e[$v]} = [];
      next unless $vaddr[$v];
      push @{$e[$v]}, ['track_name', 0, $tracknames[$v]];
      push @{$e[$v]}, ['control_change', 0, $v, 0, 0]; # bank 0
      #push @{$e[$v]}, ['patch_change', 0, $v, $patchmap[0]];
    }
    
    my $totaltime = 0;
    my $oddframe = 0;
    my @notebase = (0) x 4;
    my @currpt = (0) x 4;
    my $dotting = 0;
    my @tiecount = (0) x 4;
    my @tieflag = (0) x 4;
    my @tripflag = (0) x 4;
    my @passes = (0) x 4;     # times a voice has reached its endless repeat
    my @ends;                 # and when
    my @p = @vaddr;
    my @slide = (0) x 4;      # period change per frame
    my @volume = (0x1f) x 4;  # as in the low bits of register 0
    my @fade = ([0, 0]) x 4;  # operands of command 07
    my @last;                 # last note event of each voice
    my %soft;                 # times of noise notes that a falling triangle note drowns out
    my @nexttime = (1) x 4;
    #$opus->dump({dump_tracks => 1});
    
    for (;; $totaltime++) {
       # Quit when every voice has halted or played its loop twice.  Short loops, mostly drums, go on until then
       last unless grep { $p[$_] && $passes[$_] < 2 } 0..3;
       $oddframe = !$oddframe;	# toggle oddframe flag
VOICE:
       for (my $v = 0; $v < 4; $v++) {
         next unless $p[$v]; # skip inactive voices
         $nexttime[$v]--;
         $nexttime[$v]-- if $tripflag[$v] && $oddframe;
         next if $nexttime[$v] > 0; # wait for next time to come
         $tripflag[$v] = 0;
NOTE: {
         my $cmd = &$readsong("C", $p[$v]++, 1);
         
         if ($cmd == 0) {  # tempo
           my $tempo = &$readsong("C", $p[$v]++, 1);
        	 push @{$cevents},
        	       ['set_tempo', $totaltime, int(400_000 * $tempo / 6 + 0.5)];
         } elsif ($cmd == 1) {	# VS+9, 1
  	 $slide[$v] = &$readsong("c", $p[$v]++, 1);
         } elsif ($cmd == 2) {	# VS+C:6-7, 1
  	 my $op1 = &$readsong("C", $p[$v]++, 1);
         } elsif ($cmd == 3) {	# VS+C:0-5, 1
  	 $volume[$v] = &$readsong("C", $p[$v]++, 1) & 0x1f;
         } elsif ($cmd == 4) {	# repeat
           my ($rptcount, $rptaddr) = &$readsong("Cv", $p[$v], 3);
#printf STDERR "rpt  in: v$v opct %02x curct %02x p[v] %04x\n", $rptcount, $currpt[$v], $p[$v];
           $p[$v] += 3;
           if ($rptcount > 0) {
             if ($currpt[$v] > 0) {
               if (--$currpt[$v] > 0) {
                 $p[$v] = $rptaddr;
               }
             } else {
               $currpt[$v] = $rptcount;
               $p[$v] = $rptaddr;
             }
  	 } else {
  	   #repeat forever
  	   $passes[$v]++;
  	   push @{$ends[$v]}, $totaltime;
  	   $p[$v] = $rptaddr;
  	 }
#printf STDERR "rpt out: v$v opct %02x curct %02x p[v] %04x\n", $rptcount, $currpt[$v], $p[$v];
         } elsif ($cmd == 5) {	#octave/transpose, 1
           $notebase[$v] = &$readsong("C", $p[$v]++, 1);
         } elsif ($cmd == 6) {	#dotted note
           $dotting = 1;
         } elsif ($cmd == 7) {	# VS+D/E/F, 2
           $fade[$v] = [&$readsong("C2", $p[$v], 2)];
           $p[$v] += 2;
         } elsif ($cmd == 8) {	# VS+6:0-5,VS+14-17, 1
           my ($op1) = &$readsong("C", $p[$v]++, 1);
         } elsif ($cmd == 9) {	# halt
           $p[$v] = 0;
         } elsif ($cmd >= 0x20 && $cmd <= 0x2f) {
         	 if ($tiecount[$v] == 0) { 
         	   $tieflag[$v] = 1;  # start this note
           }
         	 $tiecount[$v] += $cmd & 7;
         } elsif ($cmd >= 0x30 && $cmd <= 0x3f) {
           #&print_cmd('Set VS+5:7', 0);
           $tripflag[$v] = 1;
         } else {
           # note
           my $duridx = ($cmd & 0xe0) >> 5;
           my $dur = $dotting ? $dotdurtbl[$duridx] : $durtbl[$duridx];
           $dur *= 6;  # because we set 96 MIDI ticks/qtr; NSF is 16 t/q
           $dotting = 0;
           my $len = $tripflag[$v] ? $dur * 2 / 3 : $dur;  # triplets count down 3 times in 2 frames
           
           if ($tiecount[$v] > 0 && $tieflag[$v] == 0) {
             $tiecount[$v]--;
             $last[$v][2] += $len;
           } else {
             $tieflag[$v] = 0;
             my $notenum = $cmd & 0x1f;
             if ($notenum > 0) {
        	     $notenum += $notebase[$v] + 24;
  	     $notenum -= 12 if $v == 2;  # triangle sounds an 8va lower
        	     # Without bit 4 the sound chip fades the note itself, from full volume.  The triangle has no volume.
        	     my $level = $v == 2 ? 9 : $volume[$v] & 0x10 ? $volume[$v] & 0xf : 15;
        	     my $velocity = int(127 * sqrt($level / 15) + 0.5) || 1;
        	     my ($track, $channel) = ($v, $v);
        	     if ($v == 3) {  # noise channel
        	       $soft{$totaltime} = 1 if $level <= 9;
        	       ($channel, $notenum) = (9, $game{noise}->($cmd & 0xf, $volume[$v], @{$fade[$v]}));
        	     } elsif ($v == 2 && $slide[$v] >= 14) {
        	       $track = 4;
        	       my $keys = $game{melodic}{$cursong};
        	       ($channel, $notenum) = $keys ? ($v, $keys->{$notenum}) : (9, &tom($notenum));
        	     }
        	     $last[$v] = ['note', $totaltime, $len, $channel, $notenum, $velocity];
        	     push @{$e[$track]}, $last[$v];
             }
           }
           $nexttime[$v] = $dur;
         }  # switch cmd
         last unless $p[$v];
         redo NOTE if $cmd < 0x40;  # keep going till we hit a note
       }  # note bareblock
       }  # for v
    } # for totaltime
    # The loop ends a tick after the last voice has started over
    my $endtime = (grep { $_ } @p) ? $totaltime - 1 : $totaltime;

    # The loop of the voice that is done last, for the scores
    my ($longest) = sort {$b->[1] <=> $a->[1]} grep {$_ && @$_ > 1} @ends;
    if ($longest) {
      my ($first, $second) = @$longest;
      push @$cevents, ['marker', 2 * $first - $second, 'loopStart'], ['marker', $first, 'loopEnd'];
    }

    # Voices have read past the end of the last loop
    for my $events (@e) {
      @$events = grep {$_->[0] ne 'note' || $_->[1] < $endtime} grep {@$_} @{$events || []};
      for (grep {$_->[0] eq 'note'} @$events) {
        $_->[2] = $endtime - $_->[1] if $_->[1] + $_->[2] > $endtime;
      }
    }

    # A falling triangle note together with a snare drum is one sound: a snare, or a tom if the noise is soft
    my @toms = @{$e[4] || []};
    my @head = ['track_name', 0, $tracknames[4]];
    if ($game{melodic}{$cursong}) {
      push @head, ['patch_change', 0, 2, 117];
    } else {
      my %tom = map {$_->[1] => 1} @toms;
      @{$e[3]} = grep {!($_->[0] eq 'note' && $_->[4] == 38 && $tom{$_->[1]} && $soft{$_->[1]})} @{$e[3]};
      my %snare = map {$_->[1] => 1} grep {$_->[0] eq 'note' && $_->[4] == 38} @{$e[3]};
      @toms = grep {!$snare{$_->[1]}} @toms;
    }
    $e[4] = @toms ? [@head, @toms] : undef;

    $ctrack->events_r(MIDI::Score::score_r_to_events_r($cevents));
    for ($v = 0; $v < 5; $v++) {
      next if $v == 4 && !$e[$v];
      push @{$opus->tracks_r},
      	new MIDI::Track ({'events_r' 
      			   => MIDI::Score::score_r_to_events_r($e[$v])});
    }
    #$opus->dump({dump_tracks => 1});
    $opus->write_to_file(sprintf "mid/%02x-%s.mid",
    				 $cursong, $game{titles}[$cursong]);
  }
  print STDERR "\n";
}

# GM tom for the key at which a falling triangle note starts.  By ear, Bb4 in Airman
# is a high tom, and C4 in Credits a floor tom
sub tom {
  my ($key) = @_;
  return $key >= 69 ? 50 : $key >= 66 ? 48 : $key >= 64 ? 47 : $key >= 62 ? 45 : $key >= 57 ? 43 : 41;
}

sub do_voice_txt {
  my ($vlabel, $vstart, $vnext) = @_;
  
  print OUT "$vlabel:\n";
  return unless $vstart;
  $vnext = $songptrs[$cursong+1] unless $vnext;
  
  my $notebase = 0;
  my $dotting;
  for ($v = $vstart; ; print OUT "\n") {
    printf OUT "  %04x", $v;
    $dotting = 0;
    $opcount = 0;
 redoop:
    my $vop = &get_vbyte;
   
    if ($vop == 0) {
      &print_cmd('Tempo', 1);
    } elsif ($vop == 1) {
      &print_cmd('VS+9', 1);
    } elsif ($vop == 2) {
      &print_cmd('Square Duty Cycle', 1);
    } elsif ($vop == 3) {
      &print_cmd('Vol/Env/LinCtr', 1);
    } elsif ($vop == 4) {
      my (@op) = &print_cmd('Repeat', 3);
      printf OUT " to %04x", $op[1] + 0x100 * $op[2];
      if ($op[0] > 0) {
      	printf OUT " count %d", $op[0];
      } else {
      	printf OUT " infinite";
      	last;
      }
    } elsif ($vop == 5) {
      ($notebase) = &print_cmd('Octave/Transpose', 1);
    } elsif ($vop == 6) {
      $dotting = 1;
      goto redoop;
    } elsif ($vop == 7) {
      &print_cmd('VS+D/E/F', 2);
    } elsif ($vop == 8) {
      &print_cmd('VS+6:0-5,VS+14-17', 1);
    } elsif ($vop == 9) {
      &print_cmd('Halt', 0);
      last;
    } elsif ($vop >= 0x20 && $vop <= 0x2f) {
      &print_cmd(sprintf("Tie next %d notes", $vop & 7), 0);
    } elsif ($vop >= 0x30 && $vop <= 0x3f) {
      &print_cmd('Triplet', 0);
    } else {
      # note
      my $duridx = ($vop & 0xe0) >> 5;
      my $dur = $dotting ? $dotdurtbl[$duridx] : $durtbl[$duridx];
      my $notenum = $vop & 0x1f;
      print OUT "   " x (5-$opcount);
      if ($notenum > 0) {
      	$notenum += $notebase;
      	my $notename = ('C', 'Db', 'D', 'Eb', 'E', 'F',
      			'Gb', 'G', 'Ab', 'A', 'Bb', 'B')[$notenum % 12];
      	my $octave = int($notenum / 12) + 1;
      	
      	printf OUT "%-5s", $notename . $octave;
      } else {
      	printf OUT "%-5s", 'Rest';
      }
      printf OUT " Dur %02x", $dur;
    }
  }
  print OUT "\n";
}

sub print_cmd {
  my ($descr, $operands) = @_;
  my (@operands);
  while ($operands-- > 0) {
    push @operands, &get_vbyte;
  }
  print OUT ("   " x (5-$opcount)), $descr;
  return @operands;
}

sub get_vbyte {
  my $vbyte = unpack "C", substr $buf, $v++ - 0x8000, 1;
  printf OUT " %02x", $vbyte;
  $opcount++;
  return $vbyte;
}

1;
