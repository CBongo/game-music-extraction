#!/usr/bin/perl
#
# mm2mid - megaman2.nsf to midi generator
# chris bongaarts <bong0004@tc.umn.edu>  1 April 2002
#

use FindBin;
use lib "$FindBin::Bin/..";
use CapcomSound;

$fname = "megaman2.nsf";

@songtitles = ('Flashman', 'Woodman', 'Crashman', 'Heatman',
		'Airman', 'Metalman', 'Quickman', 'Bubbleman',
		'Wily Fortress 1', 'Wily Fortress 2', 'Stage Intro',
		'Boss Battle', 'Stage Select', 'Intro 2', 'Intro 1',
		'Game Over', 'Continue', 'Wily Stage Intro',
		'Alert', 'Epilogue', 'Credits', 'Boss Victory',
		'Wily Victory', 'Powerup');

open NSF, "< $fname" or die "couldn't open $fname: $!\n";
binmode NSF;

read NSF, $buf, 0x80;
($format, $version, $totsongs, $startsong, $loadaddr, $initaddr, $playaddr,
 $songname, $artistname, $copyright, $ntsctempo, $bankinit, $paltempo,
 $palntscflags, $reserved)
    = unpack "a5C3v3Z32Z32Z32va8vCa5", $buf;

printf "Format: %s\n", $format;
printf "Version: %d\n", $version;
printf "Total songs: %d\n", $totsongs;
printf "Starting song: %d\n", $startsong;
print  "\n";
printf "Load address: %04X\n", $loadaddr;
printf "Init address: %04X\n", $initaddr;
printf "Play address: %04X\n", $playaddr;
print "\n";
printf "Song name: %s\n", $songname;
printf "Artist name: %s\n", $artistname;
printf "Copyright holder: %s\n", $copyright;
print "\n";
printf "NTSC tempo: %04X\n", $ntsctempo;
printf "PAL  tempo: %04X\n", $paltempo;
$palntscflagdescr = $palntscflags & 2 ? "Dual PAL/NTSC"
	 	  : $palntscflags & 1 ? "PAL" : "NTSC";
printf "NTSC/PAL flags: %02X (%s)\n", $palntscflags, $palntscflagdescr;
print "\n";
printf "Initial bank settings:" . (" %02X" x 8) . "\n", unpack "C8", $bankinit;
printf "Reserved:" . (" %02X" x 5) . "\n\n", unpack "C5", $reserved;

read NSF, $buf, 16380;
close NSF;

# bass drum songs going by their rhythm (docs/nes-driver-check.md)
extract(data => $buf, songs => 0x8a50, durations => 0x8975, titles => \@songtitles,
        kicks => {map {$_ => 1} (0x0d, 0x14, 0x17)}, noise => \&noise_drum);

# GM drum for a noise note.  Each song has a high noise that fades at once and a lower one on beats 2 and 4
sub noise_drum {
  my ($period, $volume, $rate, $step) = @_;
  my $fade = 4;  # frames until a third of the volume is left; the sound chip's own fade takes about 4
  if ($volume & 0x10) {
    my $steps = ($step >> 4) ? ($volume & 0xf) * 2 / 3 / ($step >> 4) : 99;
    $fade = (int($steps) + ($steps > int($steps))) * ($rate & 0x7f);
  }
  return 38 if $period > 5 || $period == 5 && $fade > 4;
  return $fade > 8 ? 46 : 42;
}
